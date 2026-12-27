"""Start the local onboarding workspace, independent of project credentials."""

from __future__ import annotations

import webbrowser
from pathlib import Path

import click


@click.command()
@click.option(
    "--directory",
    type=click.Path(file_okay=False, path_type=Path),
    help="Keep the personal library here under personal/. Default ~/.tracecraft.",
)
@click.option(
    "--port",
    type=click.IntRange(0, 65535),
    default=0,
    help="Loopback port. Zero chooses a free port.",
)
@click.option("--open/--no-open", "launch", default=True, show_default=True)
def start(directory, port, launch):
    """Choose local chat histories and search them privately in your browser.

    Only known agent locations are checked. No model, cloud account or project
    profile is used. Leave this command running while using the browser.
    """
    from tracecraft.cli.workspace import make_server
    from tracecraft.personal import Personal

    personal = Personal(directory)
    try:
        server, url = make_server(personal.store, personal.cfg, port, personal=personal)
    except OSError as exc:
        raise click.ClickException("Cannot open the local server. Try a different port.") from exc
    with server:
        click.echo(f"Local library · {personal.store.path}")
        click.echo("Keep this link private. It can import local sessions. Press Ctrl+C to stop.")
        click.echo(url)
        if launch:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
