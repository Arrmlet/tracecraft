"""Wait for task notifications, with an explicitly enabled single review turn."""

from __future__ import annotations

import json
import math
import os
import re
import signal
from contextlib import ExitStack
from pathlib import Path
from threading import current_thread, main_thread

import click

from tracecraft.config import load_config
from tracecraft.live import PROVIDERS, ProviderError
from tracecraft.replay import printable
from tracecraft.store import store_from_config
from tracecraft.validation import require


def _interrupt(signum, frame):
    # Unwind live._run so that detached provider processes get stopped too.
    raise KeyboardInterrupt


def _display(event, as_json):
    if as_json:
        click.echo(json.dumps(event, allow_nan=False))
        return
    if event["event"] == "timeout":
        click.echo("No new task events.")
        return
    click.echo(printable(f"{event['task']} · {event['status']} · {event['outcome']}"))
    if event.get("submission"):
        click.echo(f"Submission {event['submission']}")
    if event.get("revision"):
        click.echo(f"Git {event['revision']}")
    if event.get("advice"):
        click.echo(printable("Advisory response (untrusted) · " + event["advice"]))
    if event["event"] == "advisory":
        click.echo(
            "New advisory mail. Read with tracecraft resume --overview --json or tracecraft inbox"
        )
    else:
        click.echo(f"Inspect with tracecraft resume --overview --task {event['task']} --json")


def _check_profile(cfg):
    raw = os.environ.get("TRACECRAFT_CONFIG")
    require(raw and Path(raw).is_absolute(), "Set TRACECRAFT_CONFIG to a private absolute profile.")
    profile = Path(raw)
    info = profile.stat()
    require(
        profile.is_file()
        and profile.resolve(strict=True) == profile
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and json.loads(profile.read_bytes()) == cfg,
        "Use the original private profile with its own reviewer identity.",
    )


@click.command()
@click.option(
    "--task", "name", metavar="NAME", help="Watch one task. Defaults to all directed tasks."
)
@click.option("--once", is_flag=True, help="Stop after the first new notification.")
@click.option(
    "--interval",
    type=click.FloatRange(min=0.1, max=300),
    default=2.0,
    show_default=True,
    help="Seconds between storage checks. Local file events can wake the watcher sooner.",
)
@click.option("--timeout", type=click.FloatRange(min=0), help="Seconds to wait. Zero checks once.")
@click.option(
    "--review-with",
    "provider",
    type=click.Choice(PROVIDERS),
    help="Spend one CLI turn on the named task's submitted brief, note and evidence.",
)
@click.option("--submission", metavar="ID", help="Exact inspected submission ID for --review-with.")
@click.option("--model", metavar="ID", help="Model for --review-with, such as claude-opus-5-5.")
@click.option(
    "--send-to-assignee",
    "share",
    is_flag=True,
    help="Send the advice to the developer via Tracecraft mail.",
)
@click.option("--json", "as_json", is_flag=True, help="Print one JSON object per notification.")
def watch(name, once, interval, timeout, provider, submission, model, share, as_json) -> None:
    """Watch directed task changes. The default never starts a model or writes to the project.

    Review mode needs an explicit private profile, --task, --submission and a clean
    matching Git checkout. It checks once and never approves a submission.
    The provider receives no files or tools.
    """
    from tracecraft import watch as watcher

    require(os.name == "posix", "The private watcher journal requires POSIX.")
    require(
        math.isfinite(interval) and (timeout is None or math.isfinite(timeout)), "Invalid timing."
    )
    require(not provider or name, "Choose one --task for a review.")
    require(
        not provider or re.fullmatch(r"[0-9a-f]{64}", submission or ""),
        "Use --submission with the exact inspected submission ID for --review-with.",
    )
    require(
        provider or not (submission is not None or model is not None or share),
        "Use --review-with for submission, model or mail options.",
    )
    require(
        model is None or re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", model), "Invalid model."
    )
    try:
        cfg = load_config()
        if provider:
            _check_profile(cfg)
        store = store_from_config(cfg)
        with ExitStack() as stack:
            if provider and current_thread() is main_thread():
                for sig in (signal.SIGTERM, signal.SIGHUP):
                    old = signal.signal(sig, _interrupt)
                    stack.callback(signal.signal, sig, old)
            watcher.run(
                store,
                cfg,
                task=name,
                once=once or bool(provider),
                interval=interval,
                timeout=timeout,
                provider=provider,
                submission=submission,
                model=model,
                share=share,
                emit=lambda event: _display(event, as_json),
            )
    except ProviderError as exc:
        raise click.ClickException(str(exc)) from exc
    except (OSError, TypeError, KeyError, ValueError, RecursionError) as exc:
        raise click.ClickException(
            "Could not verify the profile, project or local watcher journal."
        ) from exc


@click.command()
@click.option("--json", "as_json", is_flag=True)
def usage(as_json: bool) -> None:
    """Inspect this agent's local review receipts and provider-reported usage."""
    from tracecraft.watch import review_usage

    try:
        data = review_usage(load_config())
    except (OSError, TypeError, KeyError, ValueError, RecursionError) as exc:
        raise click.ClickException("Could not read the profile or review receipts.") from exc
    if as_json:
        click.echo(json.dumps(data, indent=2, allow_nan=False))
        return
    click.echo(f"{data['completed']} of {data['count']} review reservations completed.")
    for row in data["runs"]:
        click.echo(
            printable(f"{row['task']} · {row['provider']} · {row['outcome']} · {row['submission']}")
        )
    click.echo("Provider totals where available · " + json.dumps(data["totals"]))
    click.echo("Reported prices may differ from your bill. Missing metrics are unknown.")
