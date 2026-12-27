"""Local discovery, recording and replay of coding agent sessions."""

from __future__ import annotations

import json
import math
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import click

from tracecraft.config import load_config
from tracecraft.harness import REGISTRY, get_harness
from tracecraft.mirror import (
    _lines,
    _parts,
    _session_lock,
    committed_parts,
    endpoint,
    listed_parts,
    mirror_once,
    session_prefix,
    state_path,
    upload_part,
)
from tracecraft.protocol import now_iso
from tracecraft.replay import printable, render_line
from tracecraft.store import get_store

HARNESS_CHOICES = sorted(REGISTRY)
STATE_DIR = None  # Resolve the home directory at invocation, including isolated CLI clients.


@click.group()
def session():
    """Mirror, browse and replay coding-agent sessions."""


@session.command("local")
@click.option("--harness", "name", default="claude-code", type=click.Choice(HARNESS_CHOICES))
@click.option("--cwd", type=click.Path(path_type=Path), default=Path.cwd)
def local(name, cwd):
    """Show local session IDs and paths without contacting a bucket."""
    if name != "claude-code":
        click.echo(f"{name} discovery spans all projects. Verify the exact ID before uploading.")
    sessions = get_harness(name).discover(cwd.expanduser().resolve())
    if not sessions:
        click.echo("(no local sessions)")
    for sess in sessions:
        click.echo(f"{printable(sess.session_id)}\t{str(sess.path)!r}")


def _resolve_session(harness, harness_name, cwd, session_id):
    if session_id:
        candidates = [s for s in harness.discover(cwd) if s.session_id == session_id]
        if len(candidates) > 1:
            raise click.ClickException(f"Multiple local files have session ID {session_id}")
        sess = candidates[0] if candidates else None
    else:
        sess = harness.active_session(cwd)
    if sess is None:
        raise click.ClickException(
            f"No {harness_name} session found"
            + (f" for id={session_id}" if session_id else f" in cwd={cwd}")
        )
    return sess


def _mark_ended(store, prefix, meta):
    if meta and not meta.get("ended_at"):
        meta["ended_at"] = now_iso()
        store.put_json(prefix + "meta.json", meta)
        return True
    return False


def _destination(cfg):
    target = endpoint(cfg)
    # A URL may embed credentials. Display only host and port.
    if target:
        url = urlsplit(target)
        host = url.hostname or "custom"
        if url.port is not None:
            host += f":{url.port}"
    else:
        host = "default"
    return f"{cfg.get('backend', 's3')} ({host}) {cfg['bucket']}/{cfg['project']}"


@session.command("mirror")
@click.option(
    "--harness",
    "harness_name",
    default="claude-code",
    show_default=True,
    type=click.Choice(HARNESS_CHOICES),
)
@click.option("--session-id", help="Exact local ID. Required outside Claude Code.")
@click.option(
    "--cwd",
    type=click.Path(path_type=Path),
    default=Path.cwd,
    help="Claude Code project directory. Defaults to $PWD.",
)
@click.option("--no-redact", is_flag=True, help="Disable best-effort credential redaction.")
@click.option("--min-bytes", default=1, type=click.IntRange(min=1), show_default=True)
@click.option("--follow", "-f", is_flag=True, help="Flush on an interval until Ctrl-C.")
@click.option("--interval", default=5.0, show_default=True, help="Seconds between flushes.")
@click.option(
    "--all", "all_sessions", is_flag=True, help="Follow every Claude Code session in --cwd."
)
@click.option("--dry-run", is_flag=True, help="Preview sources and target once. No bucket access.")
@click.option(
    "--allow-new-destination",
    is_flag=True,
    help="Confirm moving this exact local session to an additional destination.",
)
def mirror(
    harness_name,
    session_id,
    cwd,
    no_redact,
    min_bytes,
    follow,
    interval,
    all_sessions,
    dry_run,
    allow_new_destination,
):
    """Mirror complete JSONL records, or new Hermes rows, to the configured project.

    Claude Code defaults to the most recently active session in the project.
    Use session local for exact IDs. With --all, discover new sessions each cycle.
    """
    if not math.isfinite(interval) or interval <= 0:
        raise click.ClickException("--interval must be > 0 and finite")
    if all_sessions and session_id is not None:
        raise click.ClickException("--all mirrors every session; drop --session-id")
    if harness_name != "claude-code" and not session_id:
        raise click.ClickException(
            f"{harness_name} cannot scope discovery to --cwd. --all and automatic selection "
            f"are disabled. Use session local --harness {harness_name}, then --session-id ID."
        )
    if session_id is not None:
        session_prefix(harness_name, session_id)
    if allow_new_destination and not session_id:
        raise click.ClickException("--allow-new-destination requires an exact --session-id")

    harness = get_harness(harness_name)
    cwd = cwd.expanduser().resolve()
    # Follow one stable session even if a newer one starts mid-run.
    selected = None if all_sessions else _resolve_session(harness, harness_name, cwd, session_id)
    if dry_run:
        cfg = load_config()
        click.echo(
            f"Dry run · destination={_destination(cfg)} · "
            f"redaction={'off' if no_redact else 'on'} · no bucket access"
        )
        sessions = [selected] if selected else harness.discover(cwd)
        for sess in sessions:
            click.echo(f"{session_prefix(harness_name, sess.session_id)} from {str(sess.path)!r}")
        click.echo(f"{len(sessions)} local session(s) selected")
        return

    store, cfg = get_store()
    click.echo(f"destination={_destination(cfg)}")
    if all_sessions:
        click.echo(
            f"following ALL {harness_name} sessions in {cwd} every {interval:g}s — Ctrl-C to stop"
        )
    elif follow:
        click.echo(
            f"following {harness_name} session={selected.session_id} every {interval:g}s — Ctrl-C to stop"
        )

    seen = {}
    uploaded = 0
    try:
        while True:
            sessions = [selected] if selected else harness.discover(cwd)
            if not sessions:
                click.echo(f"nothing to follow yet in {cwd} (waiting for a session)")
            for sess in sessions:
                if sess.session_id not in seen:
                    session_prefix(harness_name, sess.session_id)
                    click.echo(f"session={sess.session_id} harness={harness_name}")
                # Sample before flushing. An append during upload can cost one
                # extra poll, but cannot advance the actual committed cursor.
                sample = harness.size(sess) if follow or all_sessions else None
                if seen.get(sess.session_id) == (sess.path, sample):
                    continue
                flushed = mirror_once(
                    store,
                    cfg,
                    harness,
                    harness_name,
                    sess,
                    no_redact,
                    min_bytes,
                    state_dir=STATE_DIR,
                    allow_new_destination=allow_new_destination,
                )
                uploaded += bool(flushed)
                # Hermes can return an empty delta after a transient SQLite
                # failure. Do not suppress retries while its row ID is unchanged.
                if flushed is None:
                    if not follow:
                        raise click.ClickException("Hermes delta unavailable. Retry this session.")
                    click.echo("Hermes delta unavailable. Retrying next poll.", err=True)
                    sample = None
                seen[sess.session_id] = (sess.path, sample)
            if not follow and not all_sessions:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        if not follow and not all_sessions:
            raise
        click.echo("\nstopping…")
        marked = 0
        for sid in seen:
            # A session still waiting for its first complete line has no manifest.
            with _locked_recording(store, cfg, sid, harness_name, missing_ok=True) as recording:
                prefix, meta, _ = recording
                marked += _mark_ended(store, prefix, meta)
        click.echo(f"marked {marked} session(s) ended")
    click.echo(f"{len(seen)} session(s) checked · {uploaded} part(s) uploaded this run")


@session.command("list")
@click.option("--harness", "harness_filter", help="Filter by harness name.")
@click.option("--limit", default=20, type=click.IntRange(min=1), show_default=True)
@click.option(
    "--sort-by", type=click.Choice(["recent", "size"]), default="recent", show_default=True
)
def list_(harness_filter, limit, sort_by):
    """List complete session IDs in the bucket."""
    store, _ = get_store()
    metas = []
    for key in store.list_keys("sessions/"):
        if not key.endswith("/meta.json") or len(key.split("/")) != 4:
            continue
        _, harness, sid, _ = key.split("/")
        if harness_filter and harness != harness_filter:
            continue
        meta = store.get_json(key)
        if meta:
            metas.append({**meta, "harness": harness, "session_id": sid})
    if sort_by == "recent":
        metas.sort(key=lambda m: m.get("last_uploaded_at", ""), reverse=True)
    else:
        metas.sort(key=lambda m: m.get("total_uploaded_bytes", 0), reverse=True)
    if not metas:
        click.echo("(no sessions)")
        return

    click.echo(f"{'HARNESS':<14} {'SESSION':<36} {'BYTES':>12} {'PARTS':>6} {'LAST UPLOAD':<25}")
    for meta in metas[:limit]:
        click.echo(
            f"{printable(meta['harness']):<14} {printable(meta['session_id']):<36} "
            f"{meta.get('total_uploaded_bytes', 0):>12,} "
            f"{len(meta.get('parts', [])):>6} "
            f"{printable(meta.get('last_uploaded_at', '-'))[:24]:<25}"
        )


def _recording_prefix(store, sid, harness):
    """Avoid selecting another harness when session IDs collide."""
    session_prefix(harness or "unknown", sid)
    if harness:
        prefix = session_prefix(harness, sid)
    else:
        matches = [
            key.removesuffix("meta.json")
            for key in store.list_keys("sessions/")
            if len(key.split("/")) == 4 and key.endswith(f"/{sid}/meta.json")
        ]
        if len(matches) > 1:
            raise click.ClickException(
                "Session ID matches multiple harnesses. Pass --harness NAME."
            )
        if not matches:
            raise click.ClickException(f"session not found: {sid}")
        prefix = session_prefix(matches[0].split("/")[1], sid)
    return prefix


def _metadata(store, prefix, *, missing_ok=False):
    meta = store.get_json(prefix + "meta.json")
    if meta is None:
        if missing_ok:
            return None
        raise click.ClickException(f"session not found: {prefix.split('/')[2]}")
    if not isinstance(meta, dict):
        raise click.ClickException("Invalid session metadata")
    return meta


@contextmanager
def _locked_recording(store, cfg, sid, harness, *, missing_ok=False):
    """Resolve the harness first, then hold the mirror lock from read through publication."""
    prefix = _recording_prefix(store, sid, harness)
    path = state_path(STATE_DIR, cfg, prefix.split("/")[1], sid)
    with _session_lock(path):
        yield prefix, _metadata(store, prefix, missing_ok=missing_ok), path


@session.command("show")
@click.argument("session_id")
@click.option("--harness", help="Disambiguate session IDs shared across harnesses.")
@click.option(
    "--tail", default=0, type=click.IntRange(min=0), help="Also print the last N raw lines."
)
def show(session_id, harness, tail):
    """Inspect metadata and check that the committed parts are present."""
    store, _ = get_store()
    prefix = _recording_prefix(store, session_id, harness)
    meta = _metadata(store, prefix)
    click.echo(json.dumps(meta, indent=2))
    keys = committed_parts(meta, prefix, listed_parts(store, prefix))
    if tail:
        click.echo("\n--- tail ---")
        for line in deque(_lines(store, meta, keys), maxlen=tail):
            click.echo(printable(line.decode("utf-8", errors="replace")))


@session.command("replay")
@click.argument("session_id", required=False)
@click.option("--harness", help="Disambiguate session IDs shared across harnesses.")
@click.option(
    "--file",
    "local_file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Read a local JSONL transcript offline instead of using a bucket.",
)
@click.option("--tail", type=click.IntRange(min=1), help="Only display the final N records.")
@click.option("--tools", is_flag=True, help="Include recognized tool arguments and results.")
def replay(session_id, harness, local_file, tail, tools):
    """Replay records in the terminal. Transcript content may be sensitive."""
    if local_file and (session_id or harness):
        raise click.UsageError("Choose a session ID or --file, not both.")
    if not local_file and not session_id:
        raise click.UsageError("Pass a session ID or --file PATH.")

    def display(lines):
        if tail:
            lines = deque(lines, maxlen=tail)
        for line in lines:
            click.echo(render_line(line, tools=tools))

    if local_file:
        with local_file.open("rb") as stream:
            display(stream)
        return
    store, _ = get_store()
    prefix = _recording_prefix(store, session_id, harness)
    meta = _metadata(store, prefix)
    keys = committed_parts(meta, prefix, listed_parts(store, prefix))
    display(_lines(store, meta, keys))


@session.command("stop")
@click.argument("session_id")
@click.option("--harness", help="Disambiguate session IDs shared across harnesses.")
def stop(session_id, harness):
    """Mark a recording ended and clear its local state. Stop live followers with Ctrl-C."""
    store, cfg = get_store()
    with _locked_recording(store, cfg, session_id, harness) as (prefix, meta, path):
        marked = _mark_ended(store, prefix, meta)
        had_state = path.exists()
        path.unlink(missing_ok=True)
    click.echo(
        f"stopped session={session_id}  state_cleared={had_state}  meta_marked_ended={marked}"
    )


@session.command("compact")
@click.argument("session_id")
@click.option("--harness", help="Disambiguate session IDs shared across harnesses.")
@click.option(
    "--keep-tail",
    default=0,
    type=click.IntRange(min=0),
    show_default=True,
    help="Leave the newest N parts untouched.",
)
def compact(session_id, harness, keep_tail):
    """Merge committed parts. Pause other writers for this session before compacting."""
    store, cfg = get_store()
    with _locked_recording(store, cfg, session_id, harness) as (prefix, meta, _):
        _compact(store, session_id, prefix, meta, keep_tail)


def _compact(store, session_id, prefix, meta, keep_tail):
    keys = committed_parts(meta, prefix, listed_parts(store, prefix))
    count = max(0, len(keys) - keep_tail)
    if count < 2:
        click.echo(f"nothing to compact: {count} mergeable part(s)")
        return

    targets = keys[:count]
    body = b"".join(_parts(store, meta, targets))
    merged = upload_part(store, prefix, 0, body)
    merged["compacted_from"] = count
    bounds = meta["parts"][count - 1].get("cursor_range")
    if bounds:
        merged["cursor_range"] = [0, bounds[1]]
    meta["parts"] = [merged, *meta["parts"][count:]]
    meta["last_compacted_at"] = now_iso()
    # Only delete committed originals after the merged part and manifest are durable.
    store.put_json(prefix + "meta.json", meta)
    for key in targets:
        store.delete(key)
    click.echo(
        f"compacted session={session_id}  merged {count} parts -> 1 "
        f"({len(body):,}B)  deleted={count}  kept_tail={keep_tail}"
    )
