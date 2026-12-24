"""tracecraft init — configure and register agent."""

import getpass
from datetime import datetime, timezone
from pathlib import Path

import click

from tracecraft.config import save_config
from tracecraft.store import store_from_config


@click.command()
@click.option(
    "--backend",
    type=click.Choice(["s3", "hf", "local"]),
    default="s3",
    help="Use S3 (default), Hugging Face Buckets or a local POSIX directory.",
)
@click.option("--endpoint", default=None, help="S3 endpoint URL (s3 backend only)")
@click.option(
    "--bucket",
    required=True,
    help="S3 name, HF handle (username/my-bucket) or absolute directory (local).",
)
@click.option(
    "--project",
    default=None,
    help="Project namespace [default: current directory name]",
)
@click.option(
    "--agent",
    default=None,
    help="Agent ID for this session [default: your OS username]",
)
@click.option(
    "--access-key",
    default=None,
    envvar="AWS_ACCESS_KEY_ID",
    help="S3 access key (env: AWS_ACCESS_KEY_ID)",
)
@click.option(
    "--secret-key",
    default=None,
    envvar="AWS_SECRET_ACCESS_KEY",
    help="S3 secret key (env: AWS_SECRET_ACCESS_KEY)",
)
@click.option(
    "--hf-token", default=None, envvar="HF_TOKEN", help="HuggingFace token (env: HF_TOKEN)"
)
@click.option(
    "--private/--public",
    "private",
    default=True,
    help="Create the bucket private (default) or public. HF only. "
    "Internal memory/transcripts should stay private.",
)
def init_cmd(backend, endpoint, bucket, project, agent, access_key, secret_key, hf_token, private):
    """Initialize tracecraft config, create bucket, and register agent."""
    if not project:
        project = Path.cwd().name
        click.echo(f"Using project '{project}' (current directory; override with --project)")
    if not agent:
        agent = getpass.getuser()
        click.echo(f"Using agent id '{agent}' (your username; override with --agent)")
    cfg = {
        "backend": backend,
        "bucket": bucket,
        "project": project,
        "agent_id": agent,
    }

    if backend == "s3":
        if not endpoint:
            raise click.ClickException("--endpoint is required for s3 backend")
        if not access_key or not secret_key:
            raise click.ClickException(
                "S3 credentials required. Pass --access-key/--secret-key, or set "
                "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in the environment."
            )
        cfg["endpoint"] = endpoint
        cfg["access_key"] = access_key
        cfg["secret_key"] = secret_key
    elif backend == "hf":
        if hf_token:
            cfg["hf_token"] = hf_token
    elif backend == "local":
        if not private:
            raise click.ClickException("Local storage is private. --public is only for HF.")
        if "/" in agent or "\\" in agent or not agent.isprintable() or not agent.strip():
            raise click.ClickException("Invalid local agent ID.")

    store = store_from_config(cfg, private=private)
    store.ensure_bucket()
    if backend == "local":
        cfg["bucket"] = store.bucket

    now = datetime.now(timezone.utc).isoformat()
    store.put_json(
        f"agents/{agent}.json",
        {
            "id": agent,
            "status": "active",
            "step": None,
            "started_at": now,
            "heartbeat": now,
            "summary": "Initialized",
        },
    )

    save_config(cfg)
    _ensure_gitignore_entry()
    click.echo(f"Initialized project '{project}' as agent '{agent}'")
    if backend == "s3":
        click.echo(f"Backend: S3  Endpoint: {endpoint}  Bucket: {bucket}")
    elif backend == "local":
        click.echo(f"Backend: Local  Project directory: {store.path}")
        click.echo("Keep the local project directory private and out of version control.")
        return
    else:
        # Report the bucket's *actual* visibility, read back from the Hub —
        # create_bucket(exist_ok=True) keeps a pre-existing bucket's setting,
        # so the --private/--public flag and reality can disagree.
        actual_private = store.bucket_privacy()
        if actual_private is None:
            visibility = "visibility unknown"
        else:
            visibility = "private" if actual_private else "PUBLIC"
        click.echo(f"Backend: HuggingFace Buckets  Bucket: {bucket} ({visibility})")
        if actual_private is False and private:
            # The bucket pre-existed as public; we asked for private but
            # create_bucket(exist_ok=True) never changes an existing bucket.
            click.echo(
                "\n"
                "  WARNING: bucket already exists and is PUBLIC.\n"
                f"  Everything tracecraft writes to '{bucket}' — shared memory, messages,\n"
                "  handoffs, and mirrored session transcripts — will be publicly visible\n"
                "  on the Hub. huggingface_hub has no update_bucket, so visibility cannot\n"
                "  be flipped in place: the only remedy is to delete the bucket and\n"
                "  re-run init so tracecraft recreates it private.\n"
                "  If public was intentional, pass --public to silence this warning.\n",
                err=True,
            )
        # Be honest about the core-promise gap on this backend (see hf.py put_json):
        # HF has no conditional-write, so atomic claims are best-effort there.
        click.echo(
            "Note: HuggingFace buckets have no conditional-write primitive, so "
            "`tracecraft claim` is best-effort (racy) here — two agents can both think "
            "they won. For safe atomic claims, use an S3-compatible backend (AWS, R2, "
            "MinIO, B2, Wasabi). Memory, messaging, handoffs, and session mirroring are "
            "unaffected.",
            err=True,
        )
    click.echo("Note: .tracecraft.json contains credentials. Keep it out of version control.")


def _ensure_gitignore_entry():
    """If cwd is a git repo, append .tracecraft.json to .gitignore so creds don't leak."""
    cwd = Path.cwd()
    if not (cwd / ".git").exists():
        return
    gi = cwd / ".gitignore"
    entry = ".tracecraft.json"
    try:
        existing = gi.read_text() if gi.exists() else ""
    except OSError:
        return
    if entry in existing.splitlines():
        return
    sep = "" if existing.endswith("\n") or not existing else "\n"
    try:
        with gi.open("a") as f:
            f.write(f"{sep}{entry}\n")
        click.echo(f"Added {entry} to .gitignore")
    except OSError:
        click.echo(
            f"warning: could not write to .gitignore — add '{entry}' manually",
            err=True,
        )
