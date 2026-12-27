"""Mirror an exact session. Only parts referenced by committed metadata are replayable."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

import click

from tracecraft.protocol import now_iso
from tracecraft.redact import merge_counts, redact

PART_RE = re.compile(r"part-(\d{5,})-[a-f0-9]{8}\.jsonl")


def session_prefix(harness_name: str, session_id: str) -> str:
    for value in (harness_name, session_id):
        if (
            not isinstance(value, str)
            or not value
            or value in {".", ".."}
            or not value.isprintable()
            or "/" in value
            or "\\" in value
        ):
            raise click.ClickException("Invalid harness or session ID")
    return f"sessions/{harness_name}/{session_id}/"


def endpoint(cfg):
    if cfg.get("backend") == "local":
        return None
    if cfg.get("backend") == "hf":
        return os.getenv("HF_ENDPOINT", "https://huggingface.co")
    return cfg.get("endpoint") or os.getenv("AWS_ENDPOINT_URL_S3") or os.getenv("AWS_ENDPOINT_URL")


def _digest(fields):
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def state_path(state_dir, cfg, harness_name, session_id):
    """Keep endpoint credentials out of state filenames and contents."""
    state_dir = state_dir or Path.home() / ".tracecraft" / "mirror-state"
    source = _digest([harness_name, session_id])
    target = _digest([cfg.get("backend", "s3"), endpoint(cfg), cfg["bucket"], cfg["project"]])
    return state_dir / f"{source}.{target}.json"


def _has_legacy_state(path, harness_name, session_id):
    # v0.2.5 saved no destination. Never trust its cursor for an empty bucket.
    legacy = path.parent / f"{session_id}.json"
    if legacy.exists():
        try:
            return json.loads(legacy.read_text()).get("harness", harness_name) == harness_name
        except (OSError, ValueError, AttributeError):
            return True
    return False


@contextlib.contextmanager
def _session_lock(state_file):
    """Serialize local manifest changes and first-destination checks per session."""
    state_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # No POSIX locks on Windows. Use only one writer there.
        yield
        return

    lock = state_file.parent / (state_file.name.split(".")[0] + ".lock")
    with lock.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def _save_state(path, sess, harness_name, cursor, source_check=None):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        json.dump(
            {
                "session_id": sess.session_id,
                "harness": harness_name,
                "source_path": str(sess.path),
                "cursor": cursor,
                "source_check": source_check,
                "last_flush_at": now_iso(),
            },
            tmp,
        )
    os.replace(tmp.name, path)


def listed_parts(store, prefix):
    return {
        key: int(match[1])
        for key in store.list_keys(prefix)
        if (match := PART_RE.fullmatch(key.removeprefix(prefix)))
    }


def committed_parts(meta, prefix, listed):
    """Validate the manifest before replay, appending or destructive compaction.

    Gaps in sequence numbers alone are legitimate after compact --keep-tail.
    A file uploaded before a failed meta update is uncommitted. Never replay
    it in addition to committed parts or silently treat missing bytes as complete.
    """
    parts = meta.get("parts")
    if not isinstance(parts, list) or not parts:
        raise click.ClickException("Incomplete session: no parts recorded in metadata")
    keys = []
    previous = -1
    offset = 0
    total = 0
    for part in parts:
        if not isinstance(part, dict) or type(part.get("seq")) is not int:
            raise click.ClickException("Invalid session part metadata")
        seq = part["seq"]
        name = f"part-{seq:05d}-{part.get('uuid')}.jsonl"
        if seq <= previous or not PART_RE.fullmatch(name):
            raise click.ClickException("Invalid or ambiguous session part sequence")
        previous = seq
        if prefix + name not in listed:
            raise click.ClickException(f"Incomplete session: missing part {name}")
        size = part.get("uploaded_bytes")
        if type(size) is not int or size < 0:
            raise click.ClickException("Invalid session part size")
        total += size
        bounds = part.get("cursor_range")
        if bounds is None and part.get("compacted_from"):
            # Older releases discarded cursor bounds during compaction.
            offset = None
        elif (
            not isinstance(bounds, list)
            or len(bounds) != 2
            or any(type(v) is not int for v in bounds)
            or bounds[0] < 0
            or (offset is not None and bounds[0] != offset)
            or bounds[1] < bounds[0]
        ):
            raise click.ClickException(f"Incomplete session: gap or overlap before {name}")
        else:
            offset = bounds[1]
        keys.append(prefix + name)

    if total != meta.get("total_uploaded_bytes", total):
        raise click.ClickException("Incomplete session: manifest byte count differs from parts")
    extra = len(listed) - len(keys)
    if extra:
        click.echo(f"Warning: ignoring {extra} uncommitted part(s) absent from meta.json", err=True)
    return keys


def _parts(store, meta, keys):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "part.jsonl"
        for key, part in zip(keys, meta["parts"]):
            store.get_file(key, str(path))
            body = path.read_bytes()
            if part.get("uploaded_bytes") != len(body):
                raise click.ClickException(f"Incomplete session: unexpected size for {key}")
            yield body


def _lines(store, meta, keys):
    # Older sessions may split a UTF-8 character or a record between parts.
    pending = b""
    for body in _parts(store, meta, keys):
        *lines, pending = (pending + body).split(b"\n")
        yield from lines
    if pending:
        yield pending


def source_cursor(meta, harness_name):
    """Locate the committed offset even after a crash, migration, or lost cursor."""
    bounds = meta["parts"][-1].get("cursor_range")
    total = meta.get("total_source_bytes")
    if bounds:
        if harness_name != "hermes" and total is not None and bounds[1] != total:
            raise click.ClickException("Inconsistent source cursor and byte count")
        return bounds[1]
    if harness_name != "hermes" and type(total) is int and total >= 0:
        return total
    raise click.ClickException("This older compacted session has no recoverable source cursor")


def _source_check(stream, cursor):
    # Keep file identity and samples private. On a normal append the cost is
    # bounded even for large histories. A replaced file needs a full comparison.
    info = os.fstat(stream.fileno())
    stream.seek(0)
    start = stream.read(min(cursor, 4096))
    stream.seek(max(0, cursor - 65536))
    tail = stream.read(min(cursor, 65536))
    if stream.tell() != cursor or not tail.endswith(b"\n"):
        # A v0.2.5 cursor may split a token. Never redact only its suffix.
        raise click.ClickException(
            "Cannot resume at a partial JSONL record. Mirror the complete source from "
            "the beginning in a new project using --session-id and --allow-new-destination."
        )
    return _digest(
        [
            info.st_dev,
            info.st_ino,
            getattr(info, "st_birthtime", None),
            hashlib.sha256(start + tail).hexdigest(),
        ]
    )


def _verify_prefix(stream, cursor, store, meta, keys):
    # With no matching local checkpoint, compare the committed stream once.
    # Normalize both sides for redacted, raw and compacted mixed-mode recordings.
    stream.seek(0)
    error = "Session source changed before the committed cursor. Use a fresh destination."
    for line in _lines(store, meta, keys):
        raw = stream.readline(cursor - stream.tell())
        if not raw.endswith(b"\n") or redact(raw[:-1])[0] != redact(line)[0]:
            raise click.ClickException(error)
    if stream.tell() != cursor:
        raise click.ClickException(error)


def _file_delta(harness, sess, cursor, size, path, store, meta, keys):
    # Use the same open file for the prefix check and delta. Recording hooks
    # have their own pinned reader with additional scope and size restrictions.
    pinned = getattr(harness, "stream", None)
    source = contextlib.nullcontext(pinned) if pinned is not None else sess.path.open("rb")
    with source as stream:
        check = None
        if cursor:
            check = _source_check(stream, cursor)
            try:
                saved = json.loads(path.read_bytes())
            except (OSError, ValueError, RecursionError):
                saved = None
            if not isinstance(saved, dict) or (saved.get("cursor"), saved.get("source_check")) != (
                cursor,
                check,
            ):
                _verify_prefix(stream, cursor, store, meta, keys)
                _save_state(path, sess, meta["harness"], cursor, check)
        if size == cursor:
            return b"", cursor, check
        if pinned is not None:
            chunk, _ = harness.read_new(sess, cursor)
        else:
            stream.seek(cursor)
            chunk = stream.read(size - cursor)
        complete = chunk.rfind(b"\n") + 1
        if complete != len(chunk):
            click.echo("waiting for newline on unfinished JSONL record")
            chunk = chunk[:complete]
        next_cursor = cursor + complete
        return chunk, next_cursor, _source_check(stream, next_cursor) if complete else check


def upload_part(store, prefix, seq, body):
    uniq = uuid.uuid4().hex[:8]
    name = f"part-{seq:05d}-{uniq}.jsonl"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(body)
        store.put_file(prefix + name, str(path))
    return {"seq": seq, "uuid": uniq, "uploaded_bytes": len(body), "uploaded_at": now_iso()}


def _check_claude_project(sess, chunk):
    # Distinct paths can map to the same encoded directory. Check every delta
    # so a later entry cannot silently switch to a sibling project.
    for line in io.BytesIO(chunk):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("cwd"):
            cwd = event["cwd"]
            if (
                not isinstance(cwd, str)
                or not Path(cwd).is_absolute()
                or not Path(cwd).resolve().is_relative_to(sess.cwd)
            ):
                raise click.ClickException(f"Session {sess.session_id} declares another project")


def mirror_once(
    store,
    cfg,
    harness,
    harness_name,
    sess,
    no_redact=False,
    min_bytes=1,
    *,
    state_dir=None,
    allow_new_destination=False,
):
    """Upload a complete delta for a single session. Never select another session."""
    prefix = session_prefix(harness_name, sess.session_id)
    path = state_path(state_dir, cfg, harness_name, sess.session_id)
    with _session_lock(path):
        if sess.path.is_symlink() or not sess.path.is_file():
            raise click.ClickException("Session source must be a regular, non-symlink file")
        # Confirm a new scope before the first request, even if the target
        # already has a copy of this session. Legacy scopes need remote proof.
        elsewhere = not path.exists() and any(path.parent.glob(f"{path.name.split('.')[0]}.*.json"))
        confirm = (
            f"Session {sess.session_id} has another destination or an old unscoped cursor. "
            "Preview with --dry-run, then confirm with --session-id and "
            "--allow-new-destination."
        )
        if elsewhere and not allow_new_destination:
            raise click.ClickException(confirm)
        existing = store.get_json(prefix + "meta.json")
        listed = listed_parts(store, prefix)
        if existing is not None:
            if (
                not isinstance(existing, dict)
                or existing.get("source_path") != str(sess.path)
                or existing.get("session_id") != sess.session_id
                or existing.get("harness") != harness_name
            ):
                raise click.ClickException("Session source differs from the existing recording")
            if (
                harness_name == "claude-code"
                and existing.get("cwd") is not None
                and existing["cwd"] != str(sess.cwd)
            ):
                raise click.ClickException("Existing recording belongs to another project")
            keys = committed_parts(existing, prefix, listed)
            cursor = source_cursor(existing, harness_name)
        else:
            if listed:
                click.echo(f"Warning: {len(listed)} part(s) have no committed metadata", err=True)
            if not allow_new_destination and _has_legacy_state(path, harness_name, sess.session_id):
                raise click.ClickException(confirm)
            cursor = 0
            existing = {}
            keys = []

        size = harness.size(sess)
        if size < cursor:
            raise click.ClickException("Session source shrank below the committed cursor")
        check = None
        if harness_name != "hermes":
            chunk, next_cursor, check = _file_delta(
                harness, sess, cursor, size, path, store, existing, keys
            )
        elif existing and not path.exists():
            _save_state(path, sess, harness_name, cursor)
        if size == cursor:
            click.echo(f"nothing new: session={sess.session_id} cursor={cursor:,}")
            return False

        if harness_name == "hermes":
            chunk, next_cursor = harness.read_new(sess, cursor)
            if not chunk:
                # A higher row ID was visible just before the read. The adapter
                # returns an empty delta on SQLite errors. Let --follow retry.
                return None
        if len(chunk) < min_bytes or not chunk:
            click.echo(f"no upload: session={sess.session_id} ready={len(chunk):,}B")
            return False

        if sess.cwd and harness_name == "claude-code":
            _check_claude_project(sess, chunk)
        body, counts = (chunk, {}) if no_redact else redact(chunk)
        seq = max(listed.values(), default=-1) + 1
        # Remember the scope before a partial first PUT can leave a remote
        # object without a corresponding local destination reminder.
        if not path.exists():
            _save_state(path, sess, harness_name, cursor)
        part = upload_part(store, prefix, seq, body)
        part.update(cursor_range=[cursor, next_cursor], source_bytes=len(chunk), redactions=counts)
        meta = {
            **existing,
            "schema_version": 1,
            "harness": harness_name,
            "session_id": sess.session_id,
            "source_path": str(sess.path),
            "cwd": str(sess.cwd) if sess.cwd else None,
            "agent_id": cfg.get("agent_id"),
            "started_at": existing.get("started_at", now_iso()),
            "last_uploaded_at": part["uploaded_at"],
            "ended_at": None,
            "total_source_bytes": existing.get("total_source_bytes", 0) + len(chunk),
            "total_uploaded_bytes": existing.get("total_uploaded_bytes", 0) + len(body),
            "redaction_counts": merge_counts(existing.get("redaction_counts", {}), counts),
            "parts": [*existing.get("parts", []), part],
        }
        store.put_json(prefix + "meta.json", meta)
        _save_state(path, sess, harness_name, next_cursor, check)
        click.echo(
            f"uploaded part-{seq:05d}-{part['uuid']}  source={len(chunk):,}B  "
            f"upload={len(body):,}B  redactions={counts or 'none'}"
        )
        return True
