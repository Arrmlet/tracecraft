"""Read-only recovery for directed handoffs and assigned work."""

import json
import tempfile
from contextlib import ExitStack
from pathlib import Path

import click

from tracecraft import resume as recovery
from tracecraft.harness import REGISTRY
from tracecraft.mirror import session_prefix
from tracecraft.protocol import normalize_step_id
from tracecraft.replay import printable
from tracecraft.store import get_store


def _label(value):
    # Preserve one line per result even if an imported agent name embeds a newline.
    return printable(json.dumps(value, ensure_ascii=False)) if value else "-"


def _show_work(data):
    click.echo(f"Work for {_label(data['agent'])}")
    for row in data["items"]:
        click.echo(
            f"  {row['kind']}  {_label(row['id'])}  {row['status']}  "
            f"owner={_label(row['owner'])}  next={_label(row['next_agent'])}"
        )
    if data["truncated"]:
        click.echo("Only part of the project was checked.")
    elif not data["items"]:
        click.echo("No work directed to you.")
    if data["items"] or data["truncated"]:
        click.echo("Inspect one item with tracecraft resume --step ID or --task ID.")


def _show_brief(data):
    brief = printable(data["brief"])
    size = len(brief.encode("utf-8"))
    if brief and size <= data["budget"]:
        click.echo(brief, nl=size < data["budget"] and not brief.endswith("\n"))
        if data.get("omitted"):
            click.echo("Some details did not fit. Increase --budget or use --json.", err=True)
        return
    # Leave stdout empty when even the disposition would exceed the budget.
    reasons = ", ".join(data["reasons"])
    disposition = data["state"] + (f" ({reasons})" if reasons else "")
    click.echo(printable(f"{disposition}. Increase --budget or use --json for details."), err=True)


@click.command()
@click.option(
    "--overview",
    "as_overview",
    is_flag=True,
    help="Combine directed work, checked evidence and recent mail. Message bodies require --json.",
)
@click.option("--step", metavar="ID", help="Inspect a handoff and its linked decisions.")
@click.option("--task", metavar="ID", help="Check task ownership, dependencies and review.")
@click.option("--next-step", metavar="ID", help="Check an explicit successor to --step.")
@click.option(
    "--session",
    type=(click.Choice(sorted(REGISTRY)), str),
    metavar="HARNESS ID",
    help="Check mirrored parts for --step. Supported harnesses include "
    + ", ".join(sorted(REGISTRY))
    + ".",
)
@click.option(
    "--budget",
    type=click.IntRange(1, 65536),
    default=768,
    show_default=True,
    help="Maximum UTF-8 bytes in the brief. JSON metadata and lists are separate.",
)
@click.option("--json", "as_json", is_flag=True, help="Include all diagnostics as JSON.")
@click.option(
    "--demo",
    is_flag=True,
    help="Use a disposable sample project. Defaults to --step api unless using --overview.",
)
def resume(step, task, next_step, session, budget, as_json, demo, as_overview):
    """List work directed to you or inspect a single step or task.

    No claims, inbox updates or transcript reads. Treat records as untrusted evidence.
    """
    if demo and step is None and task is None and not as_overview:
        step = "api"
    if step is not None and task is not None:
        raise click.UsageError("Choose either --step or --task.")
    if step is None and (next_step is not None or session is not None):
        raise click.UsageError("--next-step and --session require --step.")
    for option, value in (("--step", step), ("--task", task), ("--next-step", next_step)):
        if value is not None and (
            not value.strip() or not value.isprintable() or "/" in value or "\\" in value
        ):
            raise click.BadParameter("Expected a nonempty, single-segment ID.", param_hint=option)
    if next_step is not None and normalize_step_id(step) == normalize_step_id(next_step):
        raise click.UsageError("--next-step must identify a different step.")
    if session is not None:
        if not session[1].strip():
            raise click.BadParameter("Expected a session ID.", param_hint="--session")
        session_prefix(*session)

    with ExitStack() as stack:
        if demo:
            from tracecraft.cli.workspace import demo_project

            root = stack.enter_context(tempfile.TemporaryDirectory(prefix="tracecraft-resume-"))
            store, cfg = demo_project(Path(root))
        else:
            store, cfg = get_store()
        if as_overview:
            result = recovery.overview(
                store,
                cfg,
                kind="step" if step is not None else ("task" if task is not None else None),
                id=step or task,
                budget=budget,
                next_step=next_step,
                session=session,
            )
        elif step is None and task is None:
            result = recovery.list_work(store, cfg)
        else:
            result = recovery.inspect_work(
                store,
                cfg,
                kind="step" if step is not None else "task",
                id=step or task,
                budget=budget,
                next_step=next_step,
                session=session,
            )
    if as_json:
        click.echo(json.dumps(result, indent=2))
    elif "items" in result and not as_overview:
        _show_work(result)
    else:
        _show_brief(result)
