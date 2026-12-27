"""tracecraft memory — shared decisions and their effects on project work."""

import json
from pathlib import Path

import click

from tracecraft.cli.knowledge import capture, recall_command
from tracecraft.knowledge import candidates
from tracecraft.protocol import MEMORY_EDIT_BYTES, direct_children
from tracecraft.records import HISTORY_ROOT, checkout, history_prefix, memory_path, remember
from tracecraft.replay import printable
from tracecraft.store import get_store
from tracecraft.tasks import impact


@click.group()
def memory():
    """Capture, recall and maintain shared project decisions."""


memory.add_command(capture)
memory.add_command(recall_command)


def _path_to_key(path):
    """Convert S3 path back to dot notation: memory/phase1/status.json -> phase1.status"""
    stripped = path.removeprefix("memory/").removesuffix(".json")
    return stripped.replace("/", ".")


@memory.command("candidates")
@click.argument("key")
def show_candidates(key):
    """Inspect competing evidence before resolving a key with memory set."""
    memory_path(key)
    store, _ = get_store()
    click.echo(json.dumps(candidates(store, key), indent=2))


@memory.command("impact")
@click.argument("key")
@click.option("--json", "as_json", is_flag=True)
def memory_impact(key, as_json):
    """List linked handoffs, latest task submissions and downstream dependencies.

    Scans project task histories and handoffs without updating or claiming work.
    Review flags reflect changes to this key only.
    """
    store, _ = get_store()
    report = impact(store, key)
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return
    click.echo(printable(f"{key} = {report.get('value', '—')}  [{report['state']}]"))
    if report.get("source"):
        click.echo(printable(f"Source  {report['source']}"))
    for row in report["tasks"]:
        fields = ["Task", row["task"], row["status"], row["relation"]]
        if row["pin"]:
            fields.append("pin=" + row["pin"])
        if row["via"]:
            fields.append("via=" + ",".join(row["via"]))
        if row["needs_review"]:
            fields.append("needs review")
        click.echo("  ".join(fields))
    for row in report["handoffs"]:
        click.echo(printable(f"Handoff  {row['step']}  {row['status']}  pin={row['pin']}"))
    for row in report["warnings"]:
        click.echo(printable(f"Skipped  {row['step']}  {', '.join(row['warnings'])}"))
    if not report["tasks"] and not report["handoffs"]:
        click.echo("No verified links found.")


@memory.command("set")
@click.argument("key")
@click.argument("value")
@click.option("--source", help="Evidence for this decision, e.g. a test, commit or document.")
@click.option(
    "--if-version",
    help="Check the reviewed version. Requires serialized edits on Hugging Face.",
)
def memory_set(key, value, source, if_version):
    """Set a shared fact. Each update leaves a snapshot before replacing the live value."""
    memory_path(key)
    store, cfg = get_store()
    try:
        old = store.get_json(memory_path(key), max_bytes=MEMORY_EDIT_BYTES)
    except (ValueError, RecursionError) as exc:
        raise click.ClickException(
            "Current memory is invalid or exceeds 1 MiB. Inspect the stored record first."
        ) from exc
    if old is not None and not isinstance(old, dict):
        raise click.ClickException("Invalid current memory. Inspect the stored record first.")
    if if_version is not None and (not old or old.get("version") != if_version):
        raise click.ClickException(
            "Live version changed or is missing. Read the current decision first."
        )
    if old is not None and old.get("value") != value:
        click.echo(
            "Replacing an existing decision. Check memory history for earlier versions.", err=True
        )
    remember(
        store,
        cfg["agent_id"],
        key,
        value,
        source=source,
        revision=checkout(Path.cwd()),
        expected=old if if_version and cfg.get("backend") != "hf" else None,
    )
    click.echo(f"Set {key} = {value}")


@memory.command("get")
@click.argument("key")
@click.option(
    "--with-meta", is_flag=True, help="Print set_by/set_at metadata as JSON, not just the value."
)
def memory_get(key, with_meta):
    """Get a memory value by key. Exits with code 1 if not found."""
    store, _ = get_store()
    data = store.get_json(memory_path(key))
    if data is None:
        click.echo("", err=True)
        raise SystemExit(1)
    if with_meta:
        click.echo(
            json.dumps(
                {
                    "key": key,
                    **{k: data[k] for k in ("version", "revision", "dirty", "source") if k in data},
                    "value": data.get("value"),
                    "set_by": data.get("set_by"),
                    "set_at": data.get("set_at"),
                },
                indent=2,
            )
        )
    else:
        click.echo(data["value"])


@memory.command("history")
@click.argument("key")
@click.option(
    "--limit",
    default=20,
    show_default=True,
    help="Show at most the newest N versions (0 = all).",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Include metadata and whether each version matches the live value.",
)
def memory_history(key, limit, as_json):
    """Show a key's version history, oldest first. Exits with code 1 if none.

    Every `memory set` appends here; the trail survives overwrites of the
    live value. Versions are ordered by the writer's nanosecond timestamp.
    """
    store, _ = get_store()
    prefix = history_prefix(key)
    # Only direct children: the recursive prefix listing also matches nested
    # dotted keys (history of 'a' must not sweep in 'a.b' snapshots).
    hist_keys = sorted(direct_children(store.list_keys(prefix), prefix))
    if limit > 0:
        hist_keys = hist_keys[-limit:]
    if not hist_keys:
        click.echo(f"No history for {key}.", err=True)
        raise SystemExit(1)
    live = store.get_json(memory_path(key))
    rows = []
    for hk in hist_keys:
        entry = store.get_json(hk)
        if entry is None:
            continue
        rows.append({**entry, "live": {k: v for k, v in entry.items() if k != "key"} == live})
    if as_json:
        click.echo(json.dumps(rows, indent=2))
    else:
        for entry in rows:
            origin = entry.get("set_by", "?")
            flag = " [live]" if entry["live"] else ""
            click.echo(f"[{entry.get('set_at', '?')}] {origin}{flag}: {entry.get('value')}")


@memory.command("list")
@click.argument("prefix", default="")
def memory_list(prefix):
    """List memory keys, optionally filtered by prefix."""
    store, _ = get_store()
    s3_prefix = "memory/"
    if prefix:
        s3_prefix = memory_path(prefix).removesuffix(".json")
    keys = store.list_keys(s3_prefix)
    for k in keys:
        # Version snapshots are not live keys.
        if k.startswith(HISTORY_ROOT):
            continue
        dot_key = _path_to_key(k)
        if not prefix or dot_key == prefix or dot_key.startswith(prefix + "."):
            click.echo(dot_key)
