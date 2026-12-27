"""Exact, project-bound recording for asynchronous host hooks.

A hook is never allowed to discover a session. It can only checkpoint the
validated transcript identified in the host event, to a pinned destination.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import BinaryIO

from tracecraft.config import private_profile
from tracecraft.harness import Session
from tracecraft.harness.claude_code import _encode_cwd
from tracecraft.harness.codex import _ROLLOUT_RE
from tracecraft.mirror import endpoint, mirror_once
from tracecraft.store import store_from_config

# A busy hook can retry at the next turn. Never upload an unchecked partial line.
_MAX_DELTA = 32 * 1024 * 1024


def profile_config(profile: Path, root: Path) -> tuple[dict, str]:
    """Read one explicitly selected private profile, with no cwd or env fallback."""
    cfg = private_profile(profile, root)
    # Detect accidental repointing after installation. Do not fingerprint credentials.
    identity = [
        cfg.get("backend", "s3"),
        endpoint(cfg),
        cfg["bucket"],
        cfg["project"],
        cfg["agent_id"],
    ]
    return cfg, hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def event_in_root(event: dict, root: Path, expected: str) -> bool:
    return (
        event.get("hook_event_name") == expected
        and not event.get("agent_id")
        and root.is_absolute()
        and root.resolve(strict=True) == root
        and root.is_dir()
        and Path(event["cwd"]).is_absolute()
        and Path(event["cwd"]).resolve(strict=True) == root
    )


def _session(event: dict, harness: str, root: Path) -> Session:
    sid = event["session_id"]
    path = Path(event["transcript_path"])
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}", sid) or not path.is_absolute():
        raise ValueError("Invalid transcript identity")

    home = Path.home().resolve()
    if harness == "claude-code":
        expected = home / ".claude" / "projects" / _encode_cwd(root) / f"{sid}.jsonl"
        if path != expected:
            raise ValueError("Unexpected Claude project or session")
    elif harness == "codex":
        dated = path.parent.relative_to(home / ".codex" / "sessions")
        name = _ROLLOUT_RE.fullmatch(path.name)
        if not (re.fullmatch(r"\d{4}/\d{2}/\d{2}", str(dated)) and name and name["id"] == sid):
            raise ValueError("Unexpected Codex rollout")
    else:
        raise ValueError("Unsupported harness")
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Expected a regular transcript without links")
    return Session(path=path, session_id=sid, cwd=root)


class _Transcript:
    """Read a single open file, checking the native session header and each delta."""

    def __init__(self, stream: BinaryIO, name: str, session: Session):
        self.stream = stream
        self.name = name
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise ValueError("Unsafe transcript")
        self.end = info.st_size
        # Claude may prepend snapshots without a session ID. Codex starts with session_meta.
        while line := stream.readline(_MAX_DELTA + 1):
            if stream.tell() > _MAX_DELTA or not line.endswith(b"\n"):
                break
            if self._check(json.loads(line), session):
                return
        raise ValueError("No session identity in transcript")

    def _check(self, row: dict, session: Session) -> bool:
        if self.name == "codex":
            if row.get("type") not in ("session_meta", "turn_context"):
                return False
            data = row["payload"]
            sid = data.get("id") if row["type"] == "session_meta" else None
        else:
            data, sid = row, row.get("sessionId")

        cwd = data.get("cwd")
        if sid is not None and sid != session.session_id:
            raise ValueError("Wrong session in transcript")
        if cwd is not None and cwd != str(session.cwd):
            if not Path(cwd).is_absolute() or Path(cwd).resolve(strict=True) != session.cwd:
                raise ValueError("Wrong project in transcript")
        return sid is not None and cwd is not None

    def size(self, session: Session) -> int:
        return self.end

    def read_new(self, session: Session, cursor: int) -> tuple[bytes, int]:
        if not 0 <= self.end - cursor <= _MAX_DELTA or cursor < 0:
            raise ValueError("Check transcript manually")
        self.stream.seek(cursor)
        chunk = self.stream.read(self.end - cursor)
        chunk = chunk[: chunk.rfind(b"\n") + 1]
        if not chunk:
            raise ValueError("No complete lines yet")
        for line in chunk.splitlines():
            self._check(json.loads(line), session)
        return chunk, cursor + len(chunk)


def _capture(transcript, session, harness, cfg, destination):
    """Only upload extracted evidence. Cache hashes after successful publication."""
    from tracecraft.extract import extract
    from tracecraft.knowledge import publish
    from tracecraft.records import fingerprint

    # Revalidate the complete bounded input, including identity and project on every event.
    # Incomplete JSONL tails are held until they are complete.
    chunk, _ = transcript.read_new(session, 0)
    scope = fingerprint(
        {
            "destination": destination,
            "root": str(session.cwd),
            "session": session.session_id,
            "host": harness,
        }
    )
    # Distinguish equal line numbers across sessions without publishing a
    # native session ID, project path or full local checkpoint identifier.
    source = f"{harness}.{scope[:24]}.jsonl"
    candidates = extract(chunk.decode("utf-8"), format=harness, source=source)
    if not candidates:
        return
    directory = Path.home() / ".tracecraft" / "memory-checkpoints"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    cursor = directory / f"{scope}.json"
    try:
        sent = set(json.loads(cursor.read_text()))
    except (OSError, TypeError, ValueError):
        sent = set()
    by_id = {fingerprint(item): item for item in candidates}
    pending = [digest for digest in by_id if digest not in sent]
    if not pending:
        return
    store = store_from_config(cfg)
    if cfg.get("backend") == "hf" and store.bucket_privacy() is not True:
        return
    # Persist each receipt. A host timeout can then retry the unfinished suffix.
    # Concurrent callbacks may repeat an immutable upload. No transcript is cached.
    sent.intersection_update(by_id)
    for digest in pending:
        publish(store, [by_id[digest]])
        sent.add(digest)
        with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as tmp:
            json.dump(sorted(sent), tmp)
        Path(tmp.name).replace(cursor)


def checkpoint(
    event: dict, harness: str, root: Path, profile: Path, destination: str, *, memory_only=False
) -> None:
    if not event_in_root(event, root, "Stop"):
        return
    session = _session(event, harness, root)
    cfg, current = profile_config(profile, root)
    if current != destination:
        return
    with session.path.open("rb") as stream:
        transcript = _Transcript(stream, harness, session)
        if memory_only:
            _capture(transcript, session, harness, cfg, destination)
            return
        store = store_from_config(cfg)
        if cfg.get("backend") == "hf" and store.bucket_privacy() is not True:
            return
        mirror_once(store, cfg, transcript, harness, session, no_redact=False)
