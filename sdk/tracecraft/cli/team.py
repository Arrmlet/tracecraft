"""Provision an isolated local project and route its first task to two profiles."""

from __future__ import annotations

import json
import os
import re
import shlex
import stat
from contextlib import contextmanager
from pathlib import Path

import click

from tracecraft import tasks
from tracecraft.local import Local, _open_dir, _segment
from tracecraft.s3 import PreconditionFailed
from tracecraft.validation import actor, require, text


def _root(directory, name):
    root = directory if directory is not None else Path.home() / ".tracecraft" / "teams" / name
    root = root.expanduser().absolute()
    require(
        root.anchor == "/"
        and root != root.parent
        and ".." not in root.parts
        and str(root).isprintable(),
        "Choose a regular directory without parent traversal.",
    )
    # Standard macOS aliases are system-owned symlinks. Do not resolve user paths.
    if os.uname().sysname == "Darwin" and root.parts[1] in ("tmp", "var"):
        root = Path("/private", *root.parts[1:])
    require(
        all(
            p.name.casefold() != ".git" and not (p / ".git").exists() for p in (root, *root.parents)
        ),
        "Keep local team profiles and data outside Git checkouts.",
    )
    return root


@contextmanager
def _team_directory(root):
    """Walk from / without following links. Lock only the team's own directory."""
    import fcntl

    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in root.parts[1:]:
            child = _open_dir(fd, name, create=True)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            require(
                info.st_uid in (0, os.getuid())
                and (not info.st_mode & 0o022 or info.st_mode & stat.S_ISVTX),
                "Choose a trusted parent directory.",
            )
        require(
            info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "Team directory must be user-owned and private (0700).",
        )
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield not os.listdir(fd)
    finally:
        os.close(fd)


def _setup(root, name, developer, reviewer, goal):
    assignment = dict(assignee=developer, reviewer=reviewer, brief=goal, depends_on=[])
    identities = {"developer": developer, "reviewer": reviewer}
    with _team_directory(root) as new:
        profiles = Local(root, "profiles")
        store = Local(root / "data", name)
        cfg = dict(backend="local", project=name, bucket=store.bucket)
        if new:
            store.ensure_bucket()
            for role, label in identities.items():
                profiles.put_json(f"{role}.json", dict(cfg, agent_id=label), if_none_match=True)
                store.put_json(
                    f"agents/{label}.json",
                    dict(id=label, status="configured", step=None, heartbeat=None),
                    if_none_match=True,
                )
            row = tasks.advance(store, {"agent_id": "owner"}, name, "assigned", **assignment)
        else:
            # A retry must never overwrite profiles, restart work or adopt another project.
            for folder in (profiles.path, root / "data", store.path):
                info = folder.lstat()
                require(
                    stat.S_ISDIR(info.st_mode)
                    and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077,
                    "Expected private team directories without links.",
                )
            for role, label in identities.items():
                filename = f"{role}.json"
                info = (profiles.path / filename).lstat()
                require(
                    stat.S_ISREG(info.st_mode)
                    and info.st_uid == os.getuid()
                    and info.st_nlink == 1
                    and not info.st_mode & 0o077
                    and profiles.get_json(filename, max_bytes=65536) == dict(cfg, agent_id=label),
                    "Profile is unsafe or belongs to another team. Choose a new directory.",
                )
            row = tasks.show(store, name)
            require(
                all(row[k] == v for k, v in assignment.items()) and row["assigned_by"] == "owner",
                "Team assignment differs. Use the original goal and roles or a new directory.",
            )

    dev = str(profiles.path / "developer.json")
    review = str(profiles.path / "reviewer.json")

    def command(profile, label, *args):
        return (
            f"TRACECRAFT_CONFIG={shlex.quote(profile)} TRACECRAFT_AGENT={shlex.quote(label)} "
            + shlex.join(["tracecraft", *args])
        )

    return dict(
        task=name,
        directory=str(root),
        developer=developer,
        reviewer=reviewer,
        developer_profile=dev,
        reviewer_profile=review,
        status=row["status"],
        next_agent=row["next_agent"],
        created=new,
        commands={
            "developer": command(dev, developer, "resume", "--overview", "--json"),
            "reviewer": command(review, reviewer, "watch", "--task", name, "--once", "--json"),
            "workspace": command(dev, developer, "workspace", "--open"),
        },
    )


@click.group()
def team() -> None:
    """Set up a local team with separate developer and reviewer profiles."""


@team.command()
@click.argument("name")
@click.option("--goal", required=True, help="Single-line brief for the first task.")
@click.option("--developer", default="codex", show_default=True, help="Developer identity.")
@click.option(
    "--reviewer", default="claude", show_default=True, help="Independent reviewer identity."
)
@click.option(
    "--directory",
    type=click.Path(path_type=Path, file_okay=False),
    help="Private team directory. Defaults to ~/.tracecraft/teams/NAME.",
)
@click.option("--json", "as_json", is_flag=True)
def start(
    name: str, goal: str, developer: str, reviewer: str, directory: Path | None, as_json: bool
) -> None:
    """Delegate NAME in a private local project. No models or background jobs are started."""
    require(os.name == "posix", "Local teams require POSIX.")
    require(
        re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", text(name, 80)),
        "Use lowercase letters, digits, dashes and underscores for the task name.",
    )
    text(goal)
    for label in (developer, reviewer):
        require(
            not actor(label).startswith("_"), "Choose an identity without a leading underscore."
        )
        require(
            len(_segment(f"{label}.json")) <= 255, "Use a shorter agent label for local storage."
        )
    require(developer.casefold() != reviewer.casefold(), "Choose an independent reviewer.")
    try:
        result = _setup(_root(directory, name), name, developer, reviewer, goal)
    except (OSError, ValueError, RuntimeError, PreconditionFailed) as exc:
        raise click.ClickException(
            "Cannot safely open this team. Choose an empty private directory without symlinks."
        ) from exc
    if as_json:
        click.echo(json.dumps(result, indent=2))
        return
    click.echo(
        f"Local team {name} · {result['status']} · developer {developer} · reviewer {reviewer}"
    )
    click.echo("No agents launched. Run the following commands in separate terminals.")
    for role, command in result["commands"].items():
        click.echo(f"\n{role.capitalize()}\n{command}")
