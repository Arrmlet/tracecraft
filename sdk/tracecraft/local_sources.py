"""Bounded, local-only discovery for the library. Discovery never reads a transcript."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

import click

from tracecraft.harness.codex import _ROLLOUT_RE
from tracecraft.harness.hermes import _decode_content
from tracecraft.local import _open_dir

_MAX_BYTES = 128 * 1024 * 1024
_CHANGED = "Local session changed or is unsafe. Refresh the list and select it again."
_HOMES = {
    "claude-code": ("CLAUDE_CONFIG_DIR", ".claude", "projects"),
    "codex": ("CODEX_HOME", ".codex", "sessions"),
    "hermes": ("HERMES_HOME", ".hermes", "state.db"),
}
_ID = re.compile(r"[\w-][\w.-]{0,254}")
_LAYOUT = {
    "claude-code": (_ID,),
    "codex": (
        re.compile("[0-9]{4}"),
        re.compile("0[1-9]|1[012]"),
        re.compile("0[1-9]|[12][0-9]|3[01]"),
    ),
    "openclaw": (_ID, "sessions"),
}


class DatabaseIssue(click.ClickException):
    """A bounded diagnostic for the picker. Never send SQLite errors or paths to JS."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Record:
    # The path stays in the server's inventory. Never accept one from a client.
    name: str
    sid: str
    group: str
    updated: float | None
    size: int | None
    stamp: str
    identity: str
    path: Path = field(repr=False)


def _checked_base(base):
    if base.anchor != "/" or base.parent == base or ".." in base.parts:
        raise click.ClickException("Choose an absolute application directory without traversal.")
    return base


def _openclaw_state():
    # OpenClaw's home is the parent of a profile. Only STATE_DIR names the profile itself.
    state = os.environ.get("OPENCLAW_STATE_DIR", "").strip()
    if state:
        return _checked_base(Path(state))
    override = os.environ.get("OPENCLAW_HOME", "").strip()
    home = _checked_base(Path(override) if override else Path.home())
    profile = os.environ.get("OPENCLAW_PROFILE", "").strip()
    if not profile or profile.lower() == "default":
        return home / ".openclaw"
    # Never silently substitute the default profile for an invalid name.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", profile):
        raise click.ClickException("Invalid OpenClaw profile name.")
    return home / f".openclaw-{profile}"


def source_root(name):
    """Resolve the same application profile for discovery and local library imports."""
    if os.name != "posix" or (name != "openclaw" and name not in _HOMES):
        raise click.ClickException("Unsupported local session source.")
    if name == "openclaw":
        return _openclaw_state() / "agents"
    key, default, leaf = _HOMES[name]
    override = os.environ.get(key)
    return _checked_base(Path(override) if override else Path.home() / default) / leaf


def _hash(*fields):
    return hashlib.sha256(repr(fields).encode()).hexdigest()


def _identity(path, info):
    return _hash(str(path), info.st_dev, info.st_ino, getattr(info, "st_birthtime", None))


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _regular(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()


@contextmanager
def _directory(path):
    """Pin every ancestor without following symlinks, even above the application root."""
    if path.anchor != "/" or ".." in path.parts:
        raise click.ClickException(_CHANGED)
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:]:
            child = _open_dir(fd, part)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _folders(fd, path, layout):
    if not layout:
        yield fd, path
        return
    part = layout[0]
    names = [part] if isinstance(part, str) else [n for n in os.listdir(fd) if part.fullmatch(n)]
    for name in names:
        # Skip disappearing folders, links and ordinary files in directory positions.
        try:
            child = _open_dir(fd, name)
        except (FileNotFoundError, NotADirectoryError):
            continue
        try:
            yield from _folders(child, path / name, layout[1:])
        finally:
            os.close(child)


def _file_record(name, root, path, info):
    if not _regular(info) or path.suffix != ".jsonl" or not _ID.fullmatch(path.stem):
        return None
    sid = path.stem
    folders = path.relative_to(root).parts[:-1]
    layout = _LAYOUT[name]
    if len(folders) != len(layout) or not all(
        v == part if isinstance(part, str) else part.fullmatch(v)
        for v, part in zip(folders, layout)
    ):
        return None
    if name == "codex":
        match = _ROLLOUT_RE.fullmatch(path.name)
        if not match:
            return None
        sid, group = match["id"], "-".join(folders)
    elif name == "openclaw":
        group = folders[0]
        sid = f"{group}__{sid}"
    else:
        # Directory labels are encoded and can be lossy. Never decode them into paths.
        home = re.sub(r"[^A-Za-z0-9]+", "-", str(Path.home()))
        group = folders[0].removeprefix(home + "-").lstrip("-") or "Claude Code"
    if not _ID.fullmatch(sid):
        return None
    identity = _identity(path, info)
    stamp = _hash(identity, _version(info))
    return Record(name, sid, group, info.st_mtime, info.st_size, stamp, identity, path)


def _files(name, root):
    with _directory(root) as fd:
        for parent, folder in _folders(fd, root, _LAYOUT[name]):
            for leaf in os.listdir(parent):
                if leaf.endswith(".jsonl"):
                    with suppress(FileNotFoundError):
                        info = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
                        if item := _file_record(name, root, folder / leaf, info):
                            yield item


def _file_bytes(record, root):
    path = record.path
    path.relative_to(root)
    with _directory(path.parent) as parent:
        # Verify both the directory entry and the pinned descriptor. Read at most the
        # selected size even if a writer appends more bytes during this operation.
        def check(info):
            if _file_record(record.name, root, path, info) != record:
                raise click.ClickException(_CHANGED)

        check(os.stat(path.name, dir_fd=parent, follow_symlinks=False))
        if record.size > _MAX_BYTES:
            raise click.ClickException("This session exceeds the local import size limit.")
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            check(os.fstat(fd))
            data = stream.read(record.size)
            check(os.fstat(fd))
        with _directory(path.parent) as current:
            check(os.stat(path.name, dir_fd=current, follow_symlinks=False))
        if len(data) != record.size:
            raise click.ClickException(_CHANGED)
        return data


def _db_state(path):
    with _directory(path.parent) as parent:

        def file(suffix):
            try:
                info = os.stat(path.name + suffix, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                if not suffix:
                    raise
                return None
            if not _regular(info):
                raise DatabaseIssue("unsafe", _CHANGED)
            return info

        main, wal, shm, journal = (file(s) for s in ("", "-wal", "-shm", "-journal"))
        # A truncated WAL contains no uncheckpointed frames. Opening it through
        # ordinary WAL mode can create a new -shm file even on a read-only handle.
        live_wal = wal is not None and wal.st_size > 0
        if (live_wal and shm is None) or (journal and journal.st_size):
            raise DatabaseIssue("busy", "Database is busy. Retry after the writer finishes.")
        identity = _identity(path, main)
        return _hash(identity, _version(main), wal and _version(wal)), identity, live_wal


@contextmanager
def _database(path: Path):
    """Share a checked read-only SQLite snapshot with other local-only adapters."""
    try:
        state = _db_state(path)
        stamp, identity, live_wal = state
        # A normal read-only connection can create sidecars for an idle WAL database.
        # Only use immutable mode with no WAL data, then recheck the snapshot.
        uri = path.as_uri() + "?mode=ro" + ("" if live_wal else "&immutable=1")
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_BYTES)
            db.executescript(
                "PRAGMA trusted_schema=OFF; PRAGMA query_only=ON; PRAGMA temp_store=MEMORY; BEGIN;"
            )
            opened = db.execute("PRAGMA database_list").fetchone()[2]
            if opened != str(path):
                raise DatabaseIssue("unsafe", _CHANGED)
            if state != _db_state(path):
                raise DatabaseIssue("changed", _CHANGED)
            yield db, stamp, identity
            if state != _db_state(path):
                raise DatabaseIssue("changed", _CHANGED)
    except FileNotFoundError:
        raise
    except (OSError, sqlite3.Error) as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise DatabaseIssue(
                "busy", "Database is busy. Retry after the writer finishes."
            ) from exc
        if isinstance(exc, PermissionError) or code in (sqlite3.SQLITE_PERM, sqlite3.SQLITE_AUTH):
            raise DatabaseIssue("access", "Access to the session database was denied.") from exc
        if code in (sqlite3.SQLITE_ERROR, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
            raise DatabaseIssue("layout", "Unrecognized session database layout.") from exc
        raise DatabaseIssue("read", "Unable to read the local session database safely.") from exc


def _columns(db, table):
    # A view can route a metadata query to a different table. Only accept real tables.
    row = db.execute("SELECT sql FROM sqlite_schema WHERE name=?", (table,)).fetchone()
    if not row or not (row[0] or "").upper().startswith("CREATE TABLE "):
        raise DatabaseIssue("layout", "Unrecognized Hermes database layout.")
    return {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}


def _sessions(db, path, stamp, identity, selected=None):
    cols = _columns(db, "sessions")
    ended = "ended_at" if "ended_at" in cols else "NULL"
    sql = f"SELECT id, started_at, {ended} AS ended FROM sessions"
    rows = (
        db.execute(sql)
        if selected is None
        else db.execute(sql + " WHERE id=? LIMIT 2", (selected.sid,))
    )
    for row in rows:
        sid = row["id"]
        if not isinstance(sid, str) or not _ID.fullmatch(sid):
            continue
        when = row["ended"] if row["ended"] is not None else row["started_at"]
        updated = (
            float(when) if isinstance(when, (int, float)) and 0 <= when < 253402300800 else None
        )
        key = _hash(identity, sid, row["started_at"])
        yield Record("hermes", sid, "Hermes sessions", updated, None, _hash(stamp, key), key, path)


def _hermes(path):
    with _database(path) as (db, stamp, identity):
        yield from _sessions(db, path, stamp, identity)


def _hermes_bytes(record, path):
    if record.path != path:
        raise click.ClickException(_CHANGED)
    out = io.BytesIO()
    with _database(path) as (db, stamp, identity):
        if list(_sessions(db, path, stamp, identity, record)) != [record]:
            raise click.ClickException(_CHANGED)
        cols = _columns(db, "messages")
        timestamp = "timestamp" if "timestamp" in cols else "NULL"
        visible = "role IN ('user','assistant')"
        if "channel" in cols:
            visible += " AND channel IS NOT 'analysis'"
        rows = db.execute(
            f"SELECT role, {timestamp} AS timestamp, CASE WHEN {visible} THEN content END AS content "
            "FROM messages WHERE session_id=? ORDER BY id",
            (record.sid,),
        )
        for row in rows:
            # Preserve line numbers of the existing adapter even for omitted tool calls.
            doc = {}
            if row["content"] is not None:
                doc = dict(
                    role=row["role"],
                    timestamp=row["timestamp"],
                    content=_decode_content(row["content"]),
                )
            out.write(json.dumps(doc, ensure_ascii=False).encode() + b"\n")
            if out.tell() > _MAX_BYTES:
                raise click.ClickException("This session exceeds the local import size limit.")
    return out.getvalue()


def discover(name: str) -> list[Record]:
    """List session metadata under a single known root. Never choose between duplicate IDs."""
    root = source_root(name)
    records = {}
    try:
        source = _hermes(root) if name == "hermes" else _files(name, root)
        for record in source:
            records[record.sid] = record if record.sid not in records else None
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise click.ClickException("Unable to inspect the local session directory safely.") from exc
    return [item for item in records.values() if item is not None]


def read(record: Record) -> bytes:
    """Read only a selected snapshot. A stale or replaced source requires a new selection."""
    root = source_root(record.name)
    try:
        if record.name == "hermes":
            return _hermes_bytes(record, root)
        return _file_bytes(record, root)
    except (OSError, TypeError, ValueError, RecursionError) as exc:
        raise click.ClickException(_CHANGED) from exc
