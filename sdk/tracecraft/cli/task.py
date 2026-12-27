"""Delegate work, inspect it and review a specific implementation."""

import json

import click

from tracecraft import tasks
from tracecraft.replay import printable
from tracecraft.store import get_store


@click.group()
def task():
    """Coordinate assigned tasks with dependencies and independent review."""


def _display(row, as_json):
    if as_json:
        click.echo(json.dumps(row, indent=2))
        return
    click.echo(printable(f"{row['task']}  {row['status']}  next={row['next_agent'] or '-'}"))
    click.echo(printable(row["brief"]))
    if "assignee" not in row:
        return
    click.echo(printable(f"assignee={row['assignee']}  reviewer={row['reviewer']}"))
    for key in ("depends_on", "blocked_by", "changed_keys"):
        if row.get(key):
            click.echo(printable(f"{key}={', '.join(row[key])}"))
    submission = row.get("submission")
    if submission:
        click.echo(
            printable(
                f"submission={submission['id']}  revision={submission.get('revision', 'unknown')}"
            )
        )
        if "revision_check" in row:
            click.echo(f"revision_check={row['revision_check']}")
        click.echo(printable(f"Implementation  {submission['note']}"))
        click.echo(printable(f"Evidence  {submission['evidence']}"))
        if submission["memory_refs"]:
            click.echo(printable(f"Linked decisions  {', '.join(submission['memory_refs'])}"))
    if row.get("review"):
        click.echo(printable(f"Review  {row['review']['note']}"))


def _advance(name, status, as_json, **fields):
    store, cfg = get_store()
    _display(tasks.advance(store, cfg, name, status, **fields), as_json)


@task.command()
@click.argument("name")
@click.option("--to", "assignee", required=True, help="Agent responsible for implementation.")
@click.option("--reviewer", required=True, help="A different agent who will verify the work.")
@click.option("--brief", required=True, help="One line of scope and acceptance criteria.")
@click.option(
    "--depends-on",
    "depends_on",
    multiple=True,
    help="Existing task ID. Repeat for multiple prerequisites.",
)
@click.option("--json", "as_json", is_flag=True)
def delegate(name, as_json, **fields):
    """Assign a new task and name an independent reviewer."""
    _advance(name, "assigned", as_json, **fields)


@task.command()
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
def start(name, as_json):
    """Begin assigned work after prerequisites are approved."""
    _advance(name, "in_progress", as_json)


@task.command()
@click.argument("name")
@click.option("--note", required=True, help="What changed.")
@click.option(
    "--evidence", required=True, help="Test result or other independently verifiable evidence."
)
@click.option(
    "--memory-key",
    "memory_keys",
    multiple=True,
    help="Pin a live decision. Repeat up to eight times.",
)
@click.option("--json", "as_json", is_flag=True)
def submit(name, as_json, **fields):
    """Hand a completed implementation to the designated reviewer."""
    _advance(name, "submitted", as_json, **fields)


@task.command()
@click.argument("name")
@click.option("--submission", required=True, help="Exact submission ID returned by task show.")
@click.option("--approve", is_flag=True, help="Accept the verified implementation.")
@click.option("--request-changes", is_flag=True, help="Return the task to the assignee.")
@click.option("--note", required=True, help="Checks performed or changes required.")
@click.option("--json", "as_json", is_flag=True)
def review(name, approve, request_changes, as_json, **fields):
    """Decide a specific submission as its reviewer."""
    if approve == request_changes:
        raise click.UsageError("Choose exactly one of --approve or --request-changes.")
    _advance(name, "approved" if approve else "changes_requested", as_json, **fields)


@task.command()
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
def show(name, as_json):
    """Check a task, its dependencies, submitted revision and decision drift."""
    store, _ = get_store()
    _display(tasks.show(store, name), as_json)


@task.command("list")
@click.option("--for-agent", help="Show only tasks awaiting this agent.")
@click.option("--json", "as_json", is_flag=True)
def task_list(for_agent, as_json):
    """List task summaries without reading mail or changing ownership."""
    store, _ = get_store()
    rows = tasks.list_tasks(store, for_agent)
    if as_json:
        click.echo(json.dumps(rows, indent=2))
    else:
        for row in rows:
            _display(row, False)
