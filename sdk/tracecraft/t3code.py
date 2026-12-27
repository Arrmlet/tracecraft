"""Read only T3 Code's local thread projections, never provider activity or events.

See pingdotgg/t3code's docs/user/thread-migration.md, docs/user/updating.md
and migrations 005_Projections.ts and 055_OrchestrationV2.ts. A migrated home
retains a separate V1 database. Only use V1 when V2 is absent.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import click

from tracecraft.local_sources import DatabaseIssue, _database
from tracecraft.records import fingerprint
from tracecraft.validation import require

_V2 = "statev2.sqlite"
_V1 = "state.sqlite"
_UNSUPPORTED = "Unrecognized T3 Code database layout."
_CHANGED = "T3 Code changed since discovery. Refresh the list and select again."


@dataclass(frozen=True)
class Record:
    name = "t3code"
    sid: str
    group: str
    updated: float | None
    stamp: str
    identity: str
    path: Path = field(repr=False)
    _thread_id: str = field(repr=False)
    size: None = None


def _require_layout(valid):
    if not valid:
        raise DatabaseIssue("layout", _UNSUPPORTED)


def _table(db, name, columns):
    # A view could include arbitrary content in metadata fields. Require ordinary tables.
    definition = db.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()
    if definition is None:
        return False
    _require_layout(
        (definition[0] or "").upper().startswith("CREATE TABLE ")
        and columns <= {r[1] for r in db.execute(f'PRAGMA table_info("{name}")')}
    )
    return True


def _threads(db, v2):
    """Metadata only. Never select project paths, titles, payloads or message content."""
    table = "orchestration_v2_projection_threads" if v2 else "projection_threads"
    messages = "orchestration_v2_projection_messages" if v2 else "projection_thread_messages"
    fields = {"thread_id", "project_id", "created_at", "updated_at", "deleted_at"}
    body_fields = {"payload_json", "streaming"} if v2 else {"text", "is_streaming"}
    _require_layout(
        _table(db, table, fields)
        and _table(db, messages, {"thread_id", "message_id", "created_at", "role"} | body_fields)
    )
    sql = f"""
        SELECT t.thread_id, t.project_id, t.created_at, t.updated_at
        FROM {table} t
        WHERE t.deleted_at IS NULL
    """
    if _table(db, "projection_projects", {"project_id", "deleted_at"}):
        sql += """ AND EXISTS (
            SELECT 1 FROM projection_projects p
            WHERE p.project_id=t.project_id AND p.deleted_at IS NULL
        )"""
    if v2 and _table(
        db, "orchestration_v2_legacy_imports", {"thread_id", "transcript_imported_at"}
    ):
        # A lazy V1 import has only previews until T3 finishes importing the transcript.
        sql += """ AND NOT EXISTS (
            SELECT 1 FROM orchestration_v2_legacy_imports i
            WHERE i.thread_id=t.thread_id AND i.transcript_imported_at IS NULL
        )"""
    return sql


@contextmanager
def _open():
    configured = os.environ.get("T3CODE_HOME")
    home = Path(configured) if configured else Path.home() / ".t3"
    require(
        home.anchor == "/" and home.parent != home and ".." not in home.parts,
        "Choose an absolute T3 Code home.",
    )
    with ExitStack() as stack:
        for filename in (_V2, _V1):
            path = home / "userdata" / filename
            try:
                db, stamp, identity = stack.enter_context(_database(path))
            except FileNotFoundError:
                continue
            yield db, path, stamp, identity, _threads(db, filename == _V2)
            return
        yield None


def _record(row, path, stamp, database):
    thread, project, created, updated = row
    _require_layout(all(isinstance(v, str) and v for v in (thread, project, created, updated)))
    try:
        value = datetime.fromisoformat(updated)
        timestamp = value.timestamp() if value.tzinfo else None
    except (TypeError, ValueError, OSError, OverflowError):
        timestamp = None
    # T3 allows imported thread IDs containing identifiers from other systems.
    # Use opaque labels for both ids instead of exposing raw paths in the browser.
    identity = fingerprint(dict(database=database, thread=thread, project=project, created=created))
    return Record(
        sid="t3-" + fingerprint(dict(thread=thread))[:32],
        group="Project " + fingerprint(dict(project=project))[:8],
        updated=timestamp,
        stamp=fingerprint(dict(identity=identity, stamp=stamp, updated=updated)),
        identity=identity,
        path=path,
        _thread_id=thread,
    )


def discover() -> list[Record]:
    try:
        with _open() as source:
            if source is None:
                return []
            db, path, stamp, identity, sql = source
            records = [_record(row, path, stamp, identity) for row in db.execute(sql)]
            _require_layout(len(records) == len({r.sid for r in records}))
            return records
    except FileNotFoundError as exc:
        raise DatabaseIssue("changed", _CHANGED) from exc


def _v2_text(raw, thread, message, role):
    try:
        data = json.loads(raw)
    except (TypeError, ValueError, RecursionError) as exc:
        raise click.ClickException("Invalid T3 Code message.") from exc
    require(
        isinstance(data, dict)
        and data.get("id") == message
        and data.get("threadId") == thread
        and data.get("role") == role,
        _UNSUPPORTED,
    )
    # Only visible user and assistant prose. A workflow can send a script as a user turn.
    if (
        data.get("workflowScript")
        or data.get("streaming")
        or data.get("notification")
        or data.get("delegatedCompletion")
        or data.get("channel") == "analysis"
        or (role == "user" and data.get("createdBy", "user") != "user")
    ):
        return None
    require(isinstance(data.get("text"), str), _UNSUPPORTED)
    return data["text"]


def _messages(db, thread, v2):
    table = "orchestration_v2_projection_messages" if v2 else "projection_thread_messages"
    body, streaming = ("payload_json", "streaming") if v2 else ("text", "is_streaming")
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * 1024 * 1024)
    rows = db.execute(
        f"""SELECT message_id, role, created_at, {body} FROM {table}
            WHERE thread_id=? AND role IN ('user','assistant') AND {streaming}=0
            ORDER BY created_at, message_id""",
        (thread,),
    )
    result = bytearray()
    for message, role, timestamp, raw in rows:
        require(
            all(isinstance(v, str) for v in (message, role, timestamp, raw))
            and role in ("user", "assistant"),
            _UNSUPPORTED,
        )
        content = _v2_text(raw, thread, message, role) if v2 else raw
        if not isinstance(content, str) or not content.strip():
            continue
        row = dict(role=role, content=content, timestamp=timestamp)
        result.extend(json.dumps(row, ensure_ascii=False).encode("utf-8", "replace"))
        result.append(10)
        require(len(result) <= 64 * 1024 * 1024, "T3 Code transcript exceeds the import limit.")
    return bytes(result)


def read(record: Record) -> bytes:
    """Revalidate the exact selected thread in the same SQLite snapshot as its messages."""
    try:
        with _open() as source:
            require(source is not None, _CHANGED)
            db, path, stamp, identity, sql = source
            row = db.execute(sql + " AND t.thread_id=?", (record._thread_id,)).fetchone()
            require(row is not None and _record(row, path, stamp, identity) == record, _CHANGED)
            return _messages(db, record._thread_id, path.name == _V2)
    except FileNotFoundError as exc:
        raise click.ClickException(_CHANGED) from exc
