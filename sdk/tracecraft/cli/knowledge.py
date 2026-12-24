"""Review local evidence, share candidates and recall a bounded context."""

from __future__ import annotations

import json
from pathlib import Path

import click

from tracecraft.extract import extract
from tracecraft.knowledge import consolidate, publish
from tracecraft.recall import recall
from tracecraft.replay import printable
from tracecraft.store import get_store


@click.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--format",
    "source_format",
    type=click.Choice(["notes", "claude-code", "codex"]),
    default="notes",
)
@click.option("--publish", "write", is_flag=True, help="Upload candidates to this project's store.")
@click.option("--json", "as_json", is_flag=True)
def capture(path, source_format, write, as_json):
    """Extract decisions from one approved file. Preview locally by default."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise click.ClickException("Select one regular file of at most 32 MiB.")
    try:
        items = extract(path.read_text(encoding="utf-8"), format=source_format, source=path.name)
    except (UnicodeError, ValueError) as exc:
        raise click.ClickException(
            "Could not extract candidates. Check input format and size."
        ) from exc
    result = {"mode": "preview", "items": items}
    if write and items:
        store, cfg = get_store()
        if cfg.get("backend") == "hf" and store.bucket_privacy() is not True:
            raise click.ClickException("Cannot confirm a private HF bucket.")
        result.update(mode="published", **publish(store, items))
    if as_json:
        click.echo(json.dumps(result, indent=2))
        return
    for item in items:
        click.echo(printable(f"{item['kind']} [{item['key']}] {item['value']} ({item['source']})"))
    if result["mode"] == "published":
        click.echo(f"Stored {result['stored']} candidates. {result['duplicates']} already stored.")
    else:
        click.echo(f"{len(items)} candidates. No uploads.")


@click.command("recall")
@click.argument("query", required=False, default="")
@click.option("--file", "files", multiple=True, help="Relevant repository path. Repeat as needed.")
@click.option("--key", "keys", multiple=True, help="Restrict to exact memory keys.")
@click.option("--limit", type=click.IntRange(1, 20), default=3, show_default=True)
@click.option("--budget", type=click.IntRange(1, 65536), default=512, show_default=True)
@click.option(
    "--tokenizer", type=click.Choice(["bytes", "cl100k_base"]), default="bytes", show_default=True
)
@click.option(
    "--json", "as_json", is_flag=True, help="Include diagnostics outside the context budget."
)
def recall_command(query, files, keys, limit, budget, tokenizer, as_json):
    """Find relevant live decisions and unconfirmed candidates without touching mail."""
    if not query.strip() and not any(f.strip() for f in files):
        raise click.UsageError("Provide a search query or --file.")
    meter = None
    if tokenizer == "cl100k_base":
        try:
            import tiktoken

            encoder = tiktoken.get_encoding(tokenizer)
        except Exception as exc:
            raise click.ClickException(
                "Install the tokenizer extra and cache cl100k_base, or use --tokenizer bytes."
            ) from exc
        meter = lambda text: len(encoder.encode_ordinary(text))  # noqa: E731
    store, _ = get_store()
    records, warnings = consolidate(store, keys=keys)
    result = recall(records, query, files=files, limit=limit, budget=budget, count_tokens=meter)
    result.update(warnings=warnings, meter=tokenizer)
    if as_json:
        click.echo(json.dumps(result, indent=2))
        return
    for warning in warnings:
        click.echo(printable(f"{warning['key']}: {warning['reason']}"), err=True)
    if result["context"]:
        click.echo(result["context"], nl=False)
    elif result["skipped_for_budget"]:
        click.echo("No complete match fits the budget.", err=True)
    else:
        click.echo("No relevant memory found.", err=True)
