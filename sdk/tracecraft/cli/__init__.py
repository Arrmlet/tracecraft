"""Tracecraft CLI — coordination layer for multi-agent AI systems."""

import sys

import click

from tracecraft import __version__
from tracecraft.cli.context import context, handoff
from tracecraft.cli.hooks import hooks
from tracecraft.cli.init_cmd import init_cmd
from tracecraft.cli.memory import memory
from tracecraft.cli.mcp import mcp
from tracecraft.cli.resume import resume as resume_command
from tracecraft.demo import demo
from tracecraft.cli.agents import agents
from tracecraft.cli.messages import send, inbox
from tracecraft.cli.task import task
from tracecraft.cli.team import team as team_command
from tracecraft.cli.watch import usage, watch as watch_command
from tracecraft.cli.thread import thread as thread_command
from tracecraft.cli.workspace import workspace as workspace_command
from tracecraft.cli.start import start
from tracecraft.cli.library import library as library_command
from tracecraft.cli.steps import claim, complete, step_status, wait_for
from tracecraft.cli.artifacts import artifact
from tracecraft.cli.session import session as session_group
from tracecraft.cli.status import status

BANNER = """
\033[36m  _                                  __ _
 | |_ _ __ __ _  ___ ___  ___ _ __ __ _ / _| |_
 | __| '__/ _` |/ __/ _ \\/ __| '__/ _` | |_| __|
 | |_| | | (_| | (_|  __/ (__| | | (_| |  _| |_
  \\__|_|  \\__,_|\\___\\___|\\___|_|  \\__,_|_|  \\__|\033[0m
"""


@click.group(invoke_without_command=True)
@click.option(
    "--personal", is_flag=True, help="Use the private local library with library or memory."
)
@click.option(
    "--directory",
    type=click.Path(file_okay=False, path_type=str),
    help="Parent directory for --personal. Defaults to ~/.tracecraft.",
)
@click.version_option(version=__version__)
@click.pass_context
def cli(ctx, personal=False, directory=None):
    """Search conversations, share project memory and coordinate agents."""
    if directory and not personal:
        raise click.UsageError("Use --directory with --personal or after start.")
    if personal:
        if ctx.invoked_subcommand not in ("library", "memory"):
            raise click.UsageError("Use --personal with library or memory.")
        from tracecraft.personal import personal_config

        ctx.meta["tracecraft.personal"] = personal_config(directory)
    if ctx.invoked_subcommand is None:
        if sys.stdout.isatty() and sys.stdin.isatty():
            ctx.invoke(start)
            return
        click.echo(BANNER)
        click.echo(
            "  \033[36mSearch conversations, share project memory and coordinate agents.\033[0m"
        )
        click.echo()
        click.echo("  \033[1mCommands:\033[0m")
        click.echo("    start          Import selected conversations and search locally")
        click.echo("    init           Configure local/S3/HF backend + project + agent")
        click.echo(
            "    session        Inspect and record sessions (local/mirror/list/show/replay/compact/stop)"
        )
        click.echo("    demo           Recover synthetic work and race two clients offline")
        click.echo("    mcp            Serve approved handoffs over read-only stdio")
        click.echo("    context        Review steps, decisions and revisions (--step/--json)")
        click.echo("    resume         Check a handoff or task and prepare a brief (--demo)")
        click.echo("    handoff        Read existing handoffs (list/show)")
        click.echo("    hooks          Generate opt-in recording and reminder commands")
        click.echo("    status         One-screen view: agents, steps, mail, sessions")
        click.echo(
            "    memory         Capture and recall decisions, inspect candidates and history"
        )
        click.echo("    thread         Ask, review, discuss and save a confirmed decision")
        click.echo("    library        Index and search conversations or export Markdown")
        click.echo("    workspace      Browse, reply and resolve in your browser (--demo)")
        click.echo("    agents         Who's online?")
        click.echo("    send           Message an agent (or _broadcast for all)")
        click.echo("    inbox          Check your messages (--new = only since last read)")
        click.echo("    claim          Claim a step (atomic locally and on supported S3 stores)")
        click.echo("    complete       Mark step done + handoff note")
        click.echo("    step-status    Check step progress")
        click.echo("    wait-for       Block until steps complete")
        click.echo("    task           Delegate, submit and independently review work")
        click.echo("    team           Set up a developer and reviewer or inspect review usage")
        click.echo("    watch          Wait for directed task events and optionally request advice")
        click.echo("    artifact       Share files (upload/download/list)")
        click.echo()
        click.echo("  \033[2mRun 'tracecraft <command> --help' for details.\033[0m")
        click.echo()


cli.add_command(init_cmd, "init")
cli.add_command(start)
cli.add_command(demo)
cli.add_command(mcp)
cli.add_command(context)
cli.add_command(resume_command)
cli.add_command(handoff)
cli.add_command(hooks)
cli.add_command(memory)
cli.add_command(task)
team_command.add_command(usage)
cli.add_command(team_command)
cli.add_command(watch_command)
cli.add_command(thread_command)
cli.add_command(workspace_command)
cli.add_command(library_command)
cli.add_command(agents)
cli.add_command(send)
cli.add_command(inbox)
cli.add_command(claim)
cli.add_command(complete)
cli.add_command(step_status, "step-status")
cli.add_command(wait_for, "wait-for")
cli.add_command(artifact)
cli.add_command(session_group)
cli.add_command(status)


def main():
    cli()
