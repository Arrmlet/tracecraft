"""Synthetic T3 Code projections based on its 005 and 055 SQLite migrations."""

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from tracecraft import library, personal, t3code
from tracecraft.cli import cli
from tracecraft.personal import Personal

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Local libraries require POSIX")
THREAD = "thread:import:private/project"
DATE = "2026-01-01T12:00:00.000Z"
USERDATA = ".t3/userdata"


def fixture(root=None, *, v2=True):
    path = (root or Path.home() / USERDATA) / ("statev2.sqlite" if v2 else "state.sqlite")
    path.parent.mkdir(exist_ok=True, parents=True)
    threads = "orchestration_v2_projection_threads" if v2 else "projection_threads"
    messages = "orchestration_v2_projection_messages" if v2 else "projection_thread_messages"
    stream, data = ("streaming", "payload_json") if v2 else ("is_streaming", "text")
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(f"""
            CREATE TABLE projection_projects (project_id TEXT PRIMARY KEY, deleted_at TEXT);
            INSERT INTO projection_projects VALUES ('/private/project',NULL), ('deleted','old');
            CREATE TABLE {threads} (
                thread_id TEXT PRIMARY KEY, project_id TEXT, created_at TEXT, updated_at TEXT,
                deleted_at TEXT, title TEXT DEFAULT 'no-disclosure'
            );
            CREATE TABLE {messages} (
                message_id TEXT PRIMARY KEY, thread_id TEXT, role TEXT, created_at TEXT,
                {stream} INTEGER, {data} TEXT
            );
        """)
        db.executemany(
            f"INSERT INTO {threads}(thread_id, project_id, created_at, updated_at, deleted_at) "
            "VALUES (?,?,?,?,?)",
            [
                (THREAD, "/private/project", DATE, DATE, None),
                ("deleted-thread", "/private/project", DATE, DATE, DATE),
                ("deleted-project", "deleted", DATE, DATE, None),
            ],
        )
        for key, thread, role, text, streaming in [
            ("2", THREAD, "assistant", "Reply", False),
            ("1", THREAD, "user", "Question", False),
            ("3", THREAD, "tool", "unwanted", False),
            ("4", THREAD, "system", "unwanted", False),
            ("5", "deleted-thread", "user", "unwanted", False),
            ("6", THREAD, "assistant", "unwanted", True),
        ]:
            value = (
                json.dumps(
                    dict(
                        id=key,
                        threadId=thread,
                        role=role,
                        text=text,
                        attachments=["unwanted"],
                        context="unwanted",
                        streaming=streaming,
                        reasoning="unwanted",
                    )
                )
                if v2
                else text
            )
            db.execute(
                f"INSERT INTO {messages} VALUES (?,?,?,?,?,?)",
                (key, thread, role, DATE, streaming, value),
            )
    return path


@pytest.mark.parametrize("v2", [True, False])
def test_projection_discovery_and_import_are_separate_and_read_only(v2, monkeypatch):
    path = fixture(v2=v2)
    before = path.read_bytes()
    sqlite_connect = sqlite3.connect
    reads = []

    def connect(*args, **kwargs):
        db = sqlite_connect(*args, **kwargs)

        def authorize(op, table, column, *_):
            if op == sqlite3.SQLITE_READ:
                reads.append((table, column))
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)
        return db

    with monkeypatch.context() as scoped:
        scoped.setattr(sqlite3, "connect", connect)
        (record,) = t3code.discover()
    assert reads
    assert all(
        not table.endswith("_messages") and column not in ("title", "payload_json", "text")
        for table, column in reads
    )
    assert record.updated == 1767268800 and record.size is None
    assert record.path == path and record.sid.startswith("t3-")
    assert "private" not in repr(record) and "no-disclosure" not in repr(record)
    data = t3code.read(record)
    assert [json.loads(line) for line in data.splitlines()] == [
        dict(role="user", content="Question", timestamp=DATE),
        dict(role="assistant", content="Reply", timestamp=DATE),
    ]
    cfg = dict(backend="local", bucket=str(Path.home() / "archive"), project="demo", agent_id="me")
    result = library.import_local(cfg, [("t3code", record, data)])
    assert result["entries"] == 2
    assert library.search(cfg, "Reply")[0]["ref"] == f"local:t3code/{record.sid}#L2"
    assert not library.search(cfg, "unwanted")
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


def test_custom_home_and_v2_precedence(tmp_path, monkeypatch):
    assert t3code.discover() == []
    fixture()
    chosen = tmp_path / "t3 #1?"
    monkeypatch.setenv("T3CODE_HOME", str(chosen))
    assert t3code.discover() == []
    v1 = fixture(chosen / "userdata", v2=False)
    (first,) = t3code.discover()
    assert first.path == v1
    v2 = fixture(chosen / "userdata")
    (second,) = t3code.discover()
    assert second.path == v2 and first.identity != second.identity
    with pytest.raises(click.ClickException):
        t3code.read(first)
    v2.write_bytes(b"corrupt")
    with pytest.raises(click.ClickException):
        t3code.discover()  # Never silently import an older V1 snapshot.


def test_v2_pending_migration_excluded_then_visible():
    path = fixture()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE orchestration_v2_legacy_imports (thread_id TEXT, transcript_imported_at TEXT)"
        )
        db.execute("INSERT INTO orchestration_v2_legacy_imports VALUES (?, NULL)", (THREAD,))
    assert t3code.discover() == []
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE orchestration_v2_legacy_imports SET transcript_imported_at=?", (DATE,))
    assert len(t3code.discover()) == 1


def test_live_wal_and_revalidation():
    path = fixture()
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        (original,) = t3code.discover()
        with db:
            db.execute(
                "UPDATE orchestration_v2_projection_threads SET updated_at='2026-08-02T01:00:00Z'"
            )
        with pytest.raises(click.ClickException):
            t3code.read(original)
        (current,) = t3code.discover()
        assert current.stamp != original.stamp
        assert current.identity == original.identity
        assert b"Question" in t3code.read(current)
        with pytest.raises(click.ClickException):
            t3code.read(replace(current, _thread_id="deleted-thread"))
        with db:
            db.execute(
                "UPDATE orchestration_v2_projection_threads SET created_at='2026-02-01T01:00:00Z'"
            )
        (replacement,) = t3code.discover()
        assert current.identity != replacement.identity


@pytest.mark.parametrize("payload", ["bad JSON", "{}", '{"threadId":"foreign","text":"unwanted"}'])
def test_invalid_v2_payload_fails_without_returning_partial_history(payload):
    path = fixture()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE orchestration_v2_projection_messages SET payload_json=? WHERE message_id='2'",
            (payload,),
        )
    (record,) = t3code.discover()
    with pytest.raises(click.ClickException):
        t3code.read(record)


def test_v2_hidden_user_scripts_and_analysis_are_excluded():
    path = fixture()
    with closing(sqlite3.connect(path)) as db, db:
        for n, fields in enumerate(
            [{"workflowScript": True}, {"channel": "analysis"}, {"createdBy": "agent"}]
        ):
            key = f"x{n}"
            data = dict(id=key, threadId=THREAD, role="user", text="unwanted", **fields)
            db.execute(
                "INSERT INTO orchestration_v2_projection_messages VALUES (?,?,?,?,?,?)",
                (key, THREAD, "user", DATE, 0, json.dumps(data)),
            )
    (record,) = t3code.discover()
    assert b"unwanted" not in t3code.read(record)

    app = Personal()
    scan = app.api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "t3code")
    (row,) = group["sessions"]
    assert row["messages"] is None
    request = dict(ticket=scan["ticket"], choices=[row["choice"]])
    result = app.api(dict(action="count", **request))
    assert result == {"items": [{"choice": row["choice"], "messages": 2}]}
    assert not library.index_path(app.cfg).exists()
    assert app.api(dict(action="import", **request))["updated"] == 1
    (item,) = app.api({"action": "home"})["items"]
    assert item["entries"] == result["items"][0]["messages"]


@pytest.mark.parametrize("link", ["root", "file", "wal"])
def test_linked_databases_and_sidecars_are_rejected(tmp_path, link):
    outside = fixture(tmp_path)
    root = Path.home() / USERDATA
    if link == "root":
        root.parent.mkdir()
        root.symlink_to(tmp_path, target_is_directory=True)
    elif link == "file":
        root.mkdir(parents=True)
        (root / outside.name).symlink_to(outside)
    else:
        db = fixture()
        db.with_name(db.name + "-wal").symlink_to(outside)
    with pytest.raises(click.ClickException):
        t3code.discover()


def test_reject_views_and_incompatible_layouts():
    path = fixture()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("ALTER TABLE orchestration_v2_projection_threads RENAME TO other")
        db.execute("CREATE VIEW orchestration_v2_projection_threads AS SELECT * FROM other")
    with pytest.raises(click.ClickException, match="layout"):
        t3code.discover()


def test_personal_cli_exact_selection_and_forget(monkeypatch):
    # Ambient project configuration must not influence a personal import.
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(Path.home() / "missing.json"))
    path = fixture()
    (selected,) = t3code.discover()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE orchestration_v2_projection_threads SET deleted_at=NULL "
            "WHERE thread_id='deleted-thread'"
        )

    def invoke(*args, error=False):
        result = CliRunner().invoke(cli, ["--personal", "library", *args, "--json"])
        if error:
            assert result.exit_code != 0
            return
        assert result.exit_code == 0, result.output
        return json.loads(result.output)

    flags = ("--harness", "t3code")
    sessions = invoke("sources", *flags)
    assert len(sessions) == 2 and selected.sid in {s["id"] for s in sessions}
    assert not any(word in json.dumps(sessions) for word in ("private", "Question", "Reply"))
    invoke("import", *flags, "--all", error=True)
    invoke("import", *flags, "--session-id", THREAD, error=True)
    assert invoke("import", *flags, "--session-id", selected.sid)["entries"] == 2
    assert invoke("search", "unwanted") == []
    (hit,) = invoke("search", "Question")
    assert hit["ref"] == f"local:t3code/{selected.sid}#L1"
    invoke("forget", *flags, "--session-id", selected.sid)
    assert not invoke("search", "Question")
    assert invoke("sources", *flags) == sessions


def test_follow_refresh_stops_at_v2_migration():
    path = fixture(v2=False)
    app = Personal()
    catalog = app.api({"action": "discover"})
    group = next(g for g in catalog["groups"] if g["name"] == "t3code")
    (item,) = group["sessions"]
    result = app.api(
        dict(action="import", ticket=catalog["ticket"], choices=[item["choice"]], follow=True)
    )
    assert result["updated"] == 1
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE projection_thread_messages SET text='Corrected' WHERE message_id='2'")
    assert app.api({"action": "sync"})["updated"] == 1
    assert app.api(dict(action="search", query="Corrected"))["items"]

    # The newer database can reuse this thread ID. It needs separate consent.
    fixture(v2=True)
    stopped = app.api({"action": "sync"})
    assert stopped["stopped"] == ["t3code/" + item["id"]]
    assert stopped["following"] == 0
    assert not app.api(dict(action="search", query="Reply"))["items"]
    assert app.api(dict(action="search", query="Corrected"))["items"]


@pytest.mark.parametrize("v2", [False, True])
def test_t3_empty_wal_without_shm_keeps_discovery_and_count_read_only(v2):
    path = fixture(v2=v2)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
    wal = path.with_name(path.name + "-wal")
    wal.touch()
    before = path.read_bytes()
    assert set(path.parent.iterdir()) == {path, wal}
    app = Personal()
    scan = app.api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "t3code")
    (row,) = group["sessions"]
    result = app.api(dict(action="count", ticket=scan["ticket"], choices=[row["choice"]]))
    assert result == {"items": [{"choice": row["choice"], "messages": 2}]}
    assert set(path.parent.iterdir()) == {path, wal}
    assert path.read_bytes() == before and wal.read_bytes() == b""
    assert not library.index_path(app.cfg).exists()


def test_t3_busy_discovery_recovers_but_changed_count_never_reselects(monkeypatch):
    path = fixture()
    wal = path.with_name(path.name + "-wal")
    wal.write_bytes(b"uncheckpointed")
    delays = []

    def checkpoint(delay):
        delays.append(delay)
        wal.write_bytes(b"")

    monkeypatch.setattr(personal.time, "sleep", checkpoint)
    app = Personal()
    scan = app.api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "t3code")
    (row,) = group["sessions"]
    assert len(delays) == 1 and not group["unavailable"]
    wal.write_bytes(b"new changes")
    request = dict(ticket=scan["ticket"], choices=[row["choice"]])
    result = app.api(dict(action="count", **request))
    assert result == {"items": [{"choice": row["choice"], "messages": None}]}
    assert app.api(dict(action="import", **request))["skipped"] == ["t3code/" + row["id"]]
    assert len(delays) == 1 and not library.index_path(app.cfg).exists()


def test_t3_unsupported_v2_reports_layout_without_retry_or_v1_fallback(monkeypatch):
    fixture(v2=False)
    path = fixture()
    with closing(sqlite3.connect(path)) as db:
        db.execute("ALTER TABLE orchestration_v2_projection_messages RENAME TO other")
    monkeypatch.setattr(personal.time, "sleep", lambda _: pytest.fail("Retried bad schema"))
    scan = Personal().api({"action": "discover"})
    group = next(g for g in scan["groups"] if g["name"] == "t3code")
    assert group["unavailable"] and group["reason"] == "layout" and not group["sessions"]
    assert str(path) not in json.dumps(scan) and THREAD not in json.dumps(scan)
