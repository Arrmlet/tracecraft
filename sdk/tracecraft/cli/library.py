"""Search and export an explicitly populated, private library."""

import json
from pathlib import Path

import click

from tracecraft import library as archive
from tracecraft.config import load_config
from tracecraft.harness import REGISTRY
from tracecraft.replay import printable
from tracecraft.store import get_store

LOCAL_CHOICES = sorted([*REGISTRY, "t3code"])


@click.group()
def library():
    """Index and search conversations and decisions on this machine."""


def _summary(result, as_json):
    if as_json:
        click.echo(json.dumps(result))
    else:
        click.echo(" · ".join(f"{key}={printable(val)}" for key, val in result.items()))


@library.command("index")
@click.option("--json", "as_json", is_flag=True)
def index(as_json):
    """Refresh mirrored sessions, current decisions and participating threads."""
    store, cfg = get_store()
    _summary(archive.index(store, cfg), as_json)


@library.command("sources")
@click.option("--harness", required=True, type=click.Choice(LOCAL_CHOICES))
@click.option("--json", "as_json", is_flag=True)
def sources(harness, as_json):
    """List session metadata across projects from one known local agent location."""
    from tracecraft.personal import discover, _summary

    rows = [_summary(row) for row in discover(harness)]
    if as_json:
        click.echo(json.dumps(rows))
    else:
        for row in rows:
            click.echo(printable(f"{row['id']} · {row['group']}"))
        click.echo(f"{len(rows)} sessions")


@library.command("import")
@click.option("--harness", required=True, type=click.Choice(LOCAL_CHOICES))
@click.option("--session-id", "session_ids", multiple=True, help="Exact ID, repeatable.")
@click.option("--cwd", type=click.Path(file_okay=False, exists=True, path_type=Path))
@click.option("--all", "all_sessions", is_flag=True, help="All Claude Code sessions in --cwd.")
@click.option("--json", "as_json", is_flag=True)
def import_cmd(harness, session_ids, cwd, all_sessions, as_json):
    """Index selected local user/assistant text. No upload, even with S3/HF configured."""
    cfg = load_config()
    if harness == "t3code" or isinstance(cfg.get("_library_root"), Path):
        from tracecraft.personal import selected_sources

        if cwd is not None or all_sessions:
            raise click.UsageError("Choose exact session IDs from library sources.")
        result = archive.import_local(cfg, selected_sources(harness, session_ids))
    else:
        result = archive.import_sessions(
            cfg, harness, session_ids=session_ids, cwd=cwd, all_sessions=all_sessions
        )
    _summary(result, as_json)


@library.command("forget")
@click.option("--harness", required=True, type=click.Choice(LOCAL_CHOICES))
@click.option("--session-id", required=True)
@click.option("--json", "as_json", is_flag=True)
def forget(harness, session_id, as_json):
    """Remove one local import from search. Originals and shared recordings stay intact."""
    _summary(archive.forget(load_config(), harness, session_id), as_json)


def _display(rows, as_json):
    if as_json:
        click.echo(json.dumps(rows))
    elif not rows:
        if isinstance(load_config().get("_library_root"), Path):
            click.echo("No matches in this personal library. Import or refresh selected sessions.")
        else:
            click.echo(
                "No matches in the local snapshot. Run 'tracecraft library index' to refresh."
            )
    else:
        for row in rows:
            click.echo(printable(f"{row['ref']} · {row['author']} · {row['created_at']}"))
            click.echo(printable(row["body"]))
            for ref in row["evidence"]:
                click.echo(f"  ↳ {printable(ref)}")
            click.echo()


@library.command("search")
@click.argument("query")
@click.option("--kind", type=click.Choice(archive.KINDS))
@click.option("--limit", default=10, type=click.IntRange(1, 100))
@click.option(
    "--vectors",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Add semantic neighbors with a local word2vec or fastText text file.",
)
@click.option("--json", "as_json", is_flag=True)
def search(query, kind, limit, vectors, as_json):
    """Search an offline snapshot. Verify live decisions before acting on results."""
    _display(archive.search(load_config(), query, kind=kind, limit=limit, vectors=vectors), as_json)


@library.command("show")
@click.argument("ref")
@click.option("--context", default=0, type=click.IntRange(0, 20), help="Adjacent turns per side.")
@click.option("--json", "as_json", is_flag=True)
def show(ref, context, as_json):
    """Read a full message from a search citation."""
    rows = archive.lookup(load_config(), ref, context=context)
    if not rows:
        raise click.ClickException("Reference not found in this library.")
    _display(rows, as_json)


@library.command("suggest")
@click.argument("ref")
@click.option("--context", default=0, type=click.IntRange(0, 20), help="Adjacent turns per side.")
@click.option("--json", "as_json", is_flag=True)
def suggest(ref, context, as_json):
    """Preview candidate memories from a citation. No uploads or decision writes."""
    result = archive.suggest(load_config(), ref, context=context)
    if as_json:
        click.echo(json.dumps(result))
        return
    for item in result["items"]:
        click.echo(printable(f"{item['kind']} [{item['key']}] {item['value']} ({item['source']})"))
    count = len(result["items"])
    label = "candidate" if count == 1 else "candidates"
    click.echo(f"{count} {label}. Review the original evidence before sharing.")


@library.command("export")
@click.argument("directory", type=click.Path(file_okay=False, path_type=Path))
@click.option("--json", "as_json", is_flag=True)
def export(directory, as_json):
    """Export the entire private snapshot as Markdown into a NEW directory."""
    _summary(archive.export(load_config(), directory), as_json)
