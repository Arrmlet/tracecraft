"""Desktop discovery uses synthetic provider homes. Do not read the developer's history."""

import io
import json
import os
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import click
import pytest

from tracecraft import library, personal
from tracecraft import local_sources as sources
from tracecraft.harness.claude_code import _encode_cwd

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires directory descriptors")
CODEX = ".codex/sessions/2026/10/17/rollout-2026-10-17T18-00-00-chat_1.jsonl"
CLAUDE = ".claude/projects/tracecraft/session-1.jsonl"
CLAW = ".openclaw/agents/main/sessions/topic.checkpoint.a.jsonl"
BODY = b'{"role":"user","content":"private words"}\n'


def file(name, data=BODY):
    path = Path.home() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    "name,relative,sid,group",
    [
        ("claude-code", CLAUDE, "session-1", "tracecraft"),
        ("codex", CODEX, "chat_1", "2026-10-17"),
        ("openclaw", CLAW, "main__topic.checkpoint.a", "main"),
    ],
)
def test_discover_metadata_only_and_revalidate(name, relative, sid, group, monkeypatch):
    assert sources.discover(name) == []
    source = file(relative)
    file(source.parent / "subagents" / "nested.jsonl")
    file(source.with_suffix(".tmp"))
    file("Documents/unrelated.jsonl")
    real_open = os.open

    def folders_only(path, flags, *args, **kwargs):
        assert flags & os.O_DIRECTORY, "Opened a transcript during discovery"
        assert flags & os.O_NOFOLLOW
        return real_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", folders_only)
        patch.setattr(Path, "open", lambda *args, **kwargs: pytest.fail("Opened a transcript"))
        (record,) = sources.discover(name)
    assert (record.name, record.sid, record.group) == (name, sid, group)
    assert record.size == len(BODY) and record.updated == source.stat().st_mtime
    assert len(record.identity) == len(record.stamp) == 64
    assert sources.read(record) == BODY
    assert sources.discover(name) == [record]
    source.write_bytes(BODY * 2)
    with pytest.raises(click.ClickException):
        sources.read(record)
    (new,) = sources.discover(name)
    assert new.stamp != record.stamp and new.identity == record.identity
    assert sources.read(new) == BODY * 2


def test_file_scope_and_duplicate_ids():
    root = Path.home()
    folder = _encode_cwd(root / "fresh_project")
    file(f".claude/projects/{folder}/main.jsonl")
    file(CLAUDE)
    file(CLAUDE.replace("/tracecraft/", "/other/"))
    file(".claude/projects/tracecraft/dir\\name.jsonl")
    file(".claude/projects/tracecraft/two\nlines.jsonl")
    file(".claude/projects/tracecraft/.hidden.jsonl")
    file(".claude/history.jsonl")
    (record,) = sources.discover("claude-code")
    assert record.group == "fresh-project" and record.sid == "main"
    file(CODEX)
    file(CODEX.replace("/10/", "/03/"))
    file(CODEX.replace("/10/", "/99/").replace("chat_1", "other"))
    file(CODEX.replace("/10/", "/23/").replace("chat_1", "other2"))
    file(CODEX.replace("rollout-", "foreign-"))
    assert sources.discover("codex") == []
    file(CLAW)
    file(CLAW.replace("main/", "other/"))
    assert {r.sid for r in sources.discover("openclaw")} == {
        "main__topic.checkpoint.a",
        "other__topic.checkpoint.a",
    }


@pytest.mark.parametrize("override", ["", "/", "relative", "/var/../tmp"])
def test_reject_unscoped_roots(monkeypatch, override):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", override)
    if override:
        with pytest.raises(click.ClickException):
            sources.discover("claude-code")
    else:
        assert sources.discover("claude-code") == []
    with pytest.raises(click.ClickException):
        sources.discover("../codex")


@pytest.mark.parametrize(
    "name,var,relative",
    [
        ("claude-code", "CLAUDE_CONFIG_DIR", CLAUDE),
        ("codex", "CODEX_HOME", CODEX),
        ("openclaw", "OPENCLAW_STATE_DIR", CLAW),
    ],
)
def test_explicit_absolute_home_and_selection_scope(name, var, relative, monkeypatch):
    root = Path.home() / "chosen"
    path = file(root / relative.split("/", 1)[1])
    assert sources.discover(name) == []
    monkeypatch.setenv(var, str(root))
    (record,) = sources.discover(name)
    assert record.path == path
    assert sources.read(record) == BODY
    with pytest.raises(click.ClickException):
        sources.read(replace(record, path=file("unselected.jsonl")))
    monkeypatch.delenv(var)
    with pytest.raises(click.ClickException):
        sources.read(record)


def test_openclaw_home_is_parent_and_state_dir_wins(monkeypatch):
    home = Path.home() / "custom"
    state = home / "explicit"
    file(CLAW)
    file(home / "agents/main/sessions/unrelated.jsonl")
    default = file(home / CLAW)
    work = file(home / ".openclaw-Work_1/agents/main/sessions/work.jsonl")
    explicit = file(state / "agents/main/sessions/exact.jsonl")
    monkeypatch.setenv("OPENCLAW_HOME", str(home))
    monkeypatch.setenv("OPENCLAW_PROFILE", " DEFAULT ")
    (first,) = sources.discover("openclaw")
    assert first.path == default
    monkeypatch.setenv("OPENCLAW_PROFILE", "Work_1")
    (current,) = sources.discover("openclaw")
    assert current.path == work and sources.read(current) == BODY
    with pytest.raises(click.ClickException):
        sources.read(first)
    monkeypatch.setenv("OPENCLAW_STATE_DIR", str(state))
    (chosen,) = sources.discover("openclaw")
    assert chosen.path == explicit
    with pytest.raises(click.ClickException):
        sources.read(current)


def test_openclaw_named_profile_under_normal_home(monkeypatch):
    file(CLAW)
    chosen = file(".openclaw-work/agents/main/sessions/work.jsonl")
    monkeypatch.setenv("OPENCLAW_PROFILE", "work")
    assert [r.path for r in sources.discover("openclaw")] == [chosen]


@pytest.mark.parametrize(
    "key,value",
    [
        ("OPENCLAW_PROFILE", "../work"),
        ("OPENCLAW_PROFILE", "-work"),
        ("OPENCLAW_PROFILE", "x" * 65),
        ("OPENCLAW_HOME", "/"),
        ("OPENCLAW_HOME", "relative"),
        ("OPENCLAW_STATE_DIR", "/tmp/../state"),
        ("OPENCLAW_STATE_DIR", "/"),
    ],
)
def test_openclaw_invalid_scope_never_falls_back_to_default(monkeypatch, key, value):
    file(CLAW)
    monkeypatch.setenv(key, value)
    with pytest.raises(click.ClickException):
        sources.discover("openclaw")


def test_skip_non_regular_links_and_links_to_other_projects():
    path = file(CLAUDE)
    other = file("unrelated/secret.jsonl")
    os.mkfifo(path.parent / "pipe.jsonl")
    (path.parent / "link.jsonl").symlink_to(other)
    (path.parent / "hard.jsonl").hardlink_to(other)
    (path.parent.parent / "link").symlink_to(other.parent)
    assert [record.path for record in sources.discover("claude-code")] == [path]


@pytest.mark.parametrize("replace_directory", [False, True])
def test_symlink_substitution_between_list_and_import(replace_directory):
    path = file(CLAUDE)
    (record,) = sources.discover("claude-code")
    victim = path.parent if replace_directory else path
    other = victim.with_suffix(".old")
    victim.rename(other)
    victim.symlink_to(other)
    with pytest.raises(click.ClickException):
        sources.read(record)


def test_file_replaced_during_open(monkeypatch):
    path = file(CLAUDE)
    (record,) = sources.discover("claude-code")
    new = file("new-file.jsonl", BODY.replace(b"private", b"another"))
    real_open = os.open

    def replace_on_open(name, flags, *args, **kwargs):
        if name == path.name:
            new.replace(path)
        return real_open(name, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", replace_on_open)
        with pytest.raises(click.ClickException):
            sources.read(record)
    (other,) = sources.discover("claude-code")
    assert record.identity != other.identity


def test_growth_during_file_read_and_size_bound(monkeypatch):
    path = file(CODEX)
    (record,) = sources.discover("codex")
    real_open = os.fdopen

    def append_when_open(fd, *args):
        with path.open("ab") as writer:
            writer.write(BODY)
        return real_open(fd, *args)

    monkeypatch.setattr(os, "fdopen", append_when_open)
    with pytest.raises(click.ClickException):
        sources.read(record)
    (current,) = sources.discover("codex")
    monkeypatch.setattr(sources, "_MAX_BYTES", 4)
    with pytest.raises(click.ClickException, match="size"):
        sources.read(current)


def hermes(path, wal=False):
    path.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(path)
    if wal:
        db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE sessions(id TEXT, started_at, ended_at, title);
        CREATE TABLE messages(id INTEGER PRIMARY KEY, session_id, role TEXT, content, timestamp, secret);
        INSERT INTO sessions VALUES ('chat', 123, 456, 'private title');
        INSERT INTO sessions VALUES ('other', 120, NULL, 'private subject');
        INSERT INTO sessions VALUES ('../bad', 1, 2, '');
        INSERT INTO messages VALUES (1, 'chat','tool','excluded result',1,'private extra');
        INSERT INTO messages VALUES (2, 'chat','user','hello',2,'private extra');
        INSERT INTO messages VALUES (3, 'other','user','excluded session',3,'private extra');
    """)
    db.execute(
        "INSERT INTO messages VALUES (4,'chat','assistant',?,4,'private extra')",
        (
            "\x00json:"
            + json.dumps([dict(type="text", text="answer"), dict(type="tool_use", text="tool")]),
        ),
    )
    db.commit()
    return db


@pytest.mark.parametrize("wal", [True, False])
def test_hermes_queries_are_read_only_select_only_requested_text(wal, monkeypatch):
    path = Path.home() / "data #1?" / "state.db"
    monkeypatch.setenv("HERMES_HOME", str(path.parent))
    assert sources.discover("hermes") == []
    with closing(hermes(path, wal)) as db:
        before = sorted(path.parent.iterdir())
        statements = []
        connect = sqlite3.connect

        def capture(url, **kwargs):
            assert "mode=ro" in url and kwargs["uri"]
            reader = connect(url, **kwargs)
            reader.set_trace_callback(statements.append)
            return reader

        monkeypatch.setattr(sqlite3, "connect", capture)
        records = {item.sid: item for item in sources.discover("hermes")}
        assert sorted(records) == ["chat", "other"]
        assert not any("messages" in s.lower() or "title" in s.lower() for s in statements)
        record = records["chat"]
        assert record.updated == 456 and records["other"].updated == 120
        assert record.size is None and "private" not in record.group
        data = sources.read(record)
        assert b"excluded" not in data and b"private" not in data
        assert list(library._transcript(io.BytesIO(data))) == [
            ("L2", "user", 2, "hello", []),
            ("L3", "assistant", 4, "answer", []),
        ]
        assert sorted(path.parent.iterdir()) == before
        db.execute("DELETE FROM sessions WHERE id='chat'")
        db.commit()
        with pytest.raises(click.ClickException):
            sources.read(record)
    # Quiescent databases left in WAL mode must not gain new -wal or -shm files.
    before = sorted(path.parent.iterdir())
    assert [r.sid for r in sources.discover("hermes")] == ["other"]
    assert sorted(path.parent.iterdir()) == before


def test_hermes_duplicate_ids_and_replaced_source():
    path = Path.home() / ".hermes/state.db"
    with closing(hermes(path)) as db:
        db.execute("INSERT INTO sessions VALUES ('other',125,NULL,'')")
        db.commit()
    (record,) = sources.discover("hermes")
    assert record.sid == "chat"
    path.rename(path.with_name("old"))
    hermes(path).close()
    with pytest.raises(click.ClickException):
        sources.read(record)


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal", "parent"])
def test_hermes_rejects_links_before_sqlite(monkeypatch, suffix):
    path = Path.home() / ".hermes/state.db"
    hermes(path).close()
    victim = path.parent if suffix == "parent" else Path(str(path) + suffix)
    if victim.exists():
        victim.rename(victim.with_suffix(".old"))
    victim.symlink_to(Path.home() / "elsewhere")
    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: pytest.fail("Followed a link"))
    with pytest.raises(click.ClickException):
        sources.discover("hermes")


def test_hermes_rejects_metadata_views_and_filters_analysis_channels():
    path = Path.home() / ".hermes/state.db"
    with closing(hermes(path)) as db:
        db.executescript("""
            ALTER TABLE messages ADD COLUMN channel;
            INSERT INTO messages VALUES (6, 'chat','assistant','internal thoughts',5,'','analysis');
        """)
        record = next(r for r in sources.discover("hermes") if r.sid == "chat")
        assert b"thoughts" not in sources.read(record)
        db.executescript("""
            DROP TABLE sessions;
            CREATE VIEW sessions AS SELECT content AS id, timestamp AS started_at FROM messages;
        """)
        with pytest.raises(click.ClickException):
            sources.discover("hermes")


def test_hermes_changes_during_snapshot_rejected():
    path = Path.home() / ".hermes/state.db"
    with closing(hermes(path, wal=True)) as writer:
        with pytest.raises(click.ClickException, match="changed"):
            with sources._database(path) as (db, _, _):
                assert db.in_transaction
                assert db.execute("PRAGMA query_only").fetchone()[0] == 1
                assert db.execute("PRAGMA trusted_schema").fetchone()[0] == 0
                db.execute("SELECT id FROM sessions").fetchall()
                writer.execute("DELETE FROM sessions WHERE id='chat'")
                writer.commit()


def test_hermes_empty_wal_without_shm_does_not_create_sidecars():
    path = Path.home() / ".hermes/state.db"
    hermes(path, wal=True).close()
    wal = path.with_name("state.db-wal")
    wal.touch()
    before = path.read_bytes()
    assert set(path.parent.iterdir()) == {path, wal}
    sessions = personal.discover("hermes")
    assert [s.sid for s in sessions] == ["chat", "other"]
    assert b"hello" in sources.read(sessions[0])
    assert set(path.parent.iterdir()) == {path, wal}
    assert path.read_bytes() == before and wal.read_bytes() == b""


def test_hermes_live_wal_without_shm_never_falls_back_to_stale_data(monkeypatch):
    path = Path.home() / ".hermes/state.db"
    hermes(path, wal=True).close()
    wal = path.with_name("state.db-wal")
    wal.write_bytes(b"uncheckpointed data")
    delays = []
    monkeypatch.setattr(personal.time, "sleep", delays.append)
    app = personal.Personal()
    scan = app.api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "hermes")
    assert group["unavailable"] and group["reason"] == "busy" and not group["sessions"]
    assert len(delays) == 2
    assert set(path.parent.iterdir()) == {path, wal}
    assert wal.read_bytes() == b"uncheckpointed data"


def test_hermes_discovery_retries_whole_changed_snapshot(monkeypatch):
    path = Path.home() / ".hermes/state.db"
    delays = []
    monkeypatch.setattr(personal.time, "sleep", delays.append)
    original = sources._sessions
    with closing(hermes(path, wal=True)) as writer:

        def race(*args):
            yield from original(*args)
            if not delays:
                with writer:
                    writer.execute("DELETE FROM sessions WHERE id='chat'")

        monkeypatch.setattr(sources, "_sessions", race)
        assert [item.sid for item in personal.discover("hermes")] == ["other"]
        assert len(delays) == 1


@pytest.mark.parametrize(
    "code, reason, attempts",
    [
        (sqlite3.SQLITE_BUSY, "busy", 3),
        (sqlite3.SQLITE_LOCKED, "busy", 3),
        (sqlite3.SQLITE_AUTH, "access", 1),
        (sqlite3.SQLITE_CORRUPT, "layout", 1),
        (sqlite3.SQLITE_IOERR, "read", 1),
    ],
)
def test_hermes_discovery_only_returns_safe_error_codes(monkeypatch, code, reason, attempts):
    path = Path.home() / ".hermes/state.db"
    hermes(path).close()
    app = personal.Personal()
    calls = []

    def fail(*args, **kwargs):
        calls.append(True)
        error = sqlite3.OperationalError(f"private details in {path}")
        error.sqlite_errorcode = code
        raise error

    monkeypatch.setattr(sqlite3, "connect", fail)
    monkeypatch.setattr(personal.time, "sleep", lambda _: None)
    scan = app.api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "hermes")
    assert group["unavailable"] and group["reason"] == reason and not group["sessions"]
    assert "private details" not in json.dumps(scan) and str(path) not in json.dumps(scan)
    assert len(calls) == attempts


def test_hermes_count_matches_import_and_excludes_tool_and_analysis_rows():
    path = Path.home() / ".hermes/state.db"
    with closing(hermes(path)) as db:
        db.executescript("""
            ALTER TABLE messages ADD COLUMN channel;
            INSERT INTO messages VALUES (6, 'chat','assistant','thinking',5,'','analysis');
            ALTER TABLE sessions ADD COLUMN message_count INTEGER DEFAULT 99;
        """)
    app = personal.Personal()
    scan = app.api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "hermes")
    row = next(item for item in group["sessions"] if item["id"] == "chat")
    assert row["messages"] is None
    request = dict(ticket=scan["ticket"], choices=[row["choice"]])
    result = app.api(dict(action="count", **request))
    assert result == {"items": [{"choice": row["choice"], "messages": 2}]}
    assert not library.index_path(app.cfg).exists()
    assert app.api(dict(action="import", **request))["updated"] == 1
    (item,) = app.api({"action": "home"})["items"]
    assert item["entries"] == result["items"][0]["messages"]
