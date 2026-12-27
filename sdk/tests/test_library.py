"""Project snapshots read committed data. Local imports never create shared records."""

import importlib
import json
import os
import sqlite3
import unicodedata
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from tracecraft import library, threads
from tracecraft.cli.library import library as commands
from tracecraft.harness.claude_code import _encode_cwd
from tracecraft.mirror import upload_part
from tracecraft.records import remember
from tracecraft.store import store_from_config


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    cfg = dict(project="demo", backend="local", agent_id="alex", bucket=str(tmp_path / "bucket"))
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(path))
    return cfg


def invoke(*args, success=True):
    result = CliRunner().invoke(commands, args)
    assert (result.exit_code == 0) == success, (result.output, result.exception)
    return result.output


def test_search_conversation_to_decision_and_back(cfg, tmp_path):
    store = store_from_config(cfg)
    reviewer = dict(cfg, agent_id="reviewer")
    thread = threads.create(
        store,
        cfg,
        mode="ask",
        subject="API units",
        body="Any prior experiments?",
        participants=["reviewer"],
        name="pricing",
    )
    thread = threads.reply(
        store,
        reviewer,
        "pricing",
        head=thread["head"],
        body="Rounding broke in the December test.",
        evidence=["results.md:43"],
    )
    closed = threads.resolve(
        store, cfg, "pricing", key="api.unit", value="Integer cents", head=thread["head"]
    )
    threads.create(
        store, reviewer, mode="ask", subject="Restricted", body="confidential", participants=["x"]
    )
    assert json.loads(invoke("index", "--json"))["updated"] == 2
    assert not library.search(cfg, "confidential")
    assert not library.search(dict(cfg, agent_id="x"), "rounding")
    (found,) = library.search(cfg, "rounding")
    assert found["source"] == "pricing" and found["evidence"] == ["results.md:43"]
    assert found["ref"] == f"thread:pricing#{thread['head']}"
    (decision,) = library.search(cfg, "cents", kind="decision")
    assert decision["evidence"] == [f"thread:pricing#{closed['head']}"]
    (outcome,) = library.lookup(cfg, decision["evidence"][0])
    assert outcome["evidence"] == [decision["ref"]]
    directory = tmp_path / "vault"
    assert json.loads(invoke("export", str(directory), "--json"))["notes"] == 2
    (thread_file,) = directory.glob("thread-*.md")
    (decision_file,) = directory.glob("decision-*.md")
    assert thread_file.name in decision_file.read_text()
    assert decision_file.name in thread_file.read_text()
    assert "confidential" not in thread_file.read_text()
    invoke("export", str(directory), success=False)

    remember(store, "alex", "api.unit", "Use mills")
    assert library.index(store, cfg) == dict(updated=1, unchanged=1, entries=5, removed=0)
    assert not library.search(cfg, "cents", kind="decision")
    assert not library.lookup(cfg, decision["ref"])
    assert library.search(cfg, "cents", kind="thread")
    store.delete("memory/api/unit.json")
    assert library.index(store, cfg)["removed"] == 1
    assert not library.search(cfg, "mills")


def test_local_import_has_no_upload_and_never_follows_unscoped_all(cfg, tmp_path, monkeypatch):
    path = Path.home() / ".codex/sessions/2026/10/20"
    path.mkdir(parents=True)
    token = "AKIA" + "A" * 16
    text = f"Testing {token} café"
    raw = [
        {"type": "event_msg", "payload": {"type": "user_message", "message": text}},
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": text}],
            },
        },
        {"payload": {"role": "assistant", "channel": "analysis", "content": "excluded"}},
        {"payload": {"role": "assistant", "content": [{"type": "tool_use", "text": "excluded"}]}},
        {
            "payload": {
                "role": "assistant",
                "content": [{"type": "output_text", "text": "response"}],
            }
        },
    ]
    file = path / "rollout-2026-10-20T12-00-00-abc.jsonl"
    file.write_text("\n".join(map(json.dumps, raw)))
    (path / "rollout-2026-10-20T12-00-01-bbb.jsonl").write_text(
        json.dumps({"role": "user", "content": "excluded"})
    )
    args = ("import", "--harness", "codex")
    invoke(*args, success=False)
    invoke(*args, "--all", success=False)
    invoke(*args, "--session-id", "abc", "--session-id", "invalid", success=False)
    assert not library.index_path(cfg).exists()
    result = json.loads(invoke(*args, "--session-id", "abc", "--json"))
    assert result["updated"] == 1 and result["entries"] == 2
    assert not Path(cfg["bucket"]).exists()
    assert not library.search(cfg, "excluded")
    assert not library.search(dict(cfg, project="another"), "café")
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", "https://never.contact.test")
    (item,) = json.loads(invoke("search", "café", "--json"))
    assert item["ref"] == "local:codex/abc#L1"
    assert "[REDACTED:aws_access_key]" in item["body"]
    assert token.encode() not in library.index_path(cfg).read_bytes()
    assert len(json.loads(invoke("show", item["ref"], "--context", "2", "--json"))) == 2
    assert not library.lookup(cfg, "missing")
    assert json.loads(invoke("index", "--json"))["entries"] == 2
    assert "unchanged=1" in invoke(*args, "--session-id", "abc")
    assert file.read_text().count(token) == 2
    assert library.index_path({**cfg, "_demo_dir": str(tmp_path)}) == library.index_path(cfg)
    assert not library.search({**cfg, "_demo_dir": tmp_path}, "café")
    forget = ("forget", "--harness", "codex", "--session-id", "abc")
    assert json.loads(invoke(*forget, "--json")) == {"removed": "codex/abc"}
    invoke(*forget, success=False)
    assert not library.search(cfg, "café")
    assert file.read_text().count(token) == 2


def test_other_local_adapters_and_claude_cwd_guard(cfg, tmp_path):
    claude = Path.home() / ".claude/projects" / _encode_cwd(tmp_path)
    claude.mkdir(parents=True)
    source = claude / "a.jsonl"
    event = {"cwd": str(tmp_path.parent), "message": {"role": "user", "content": "Currency"}}
    source.write_text(json.dumps(event))
    args = ("import", "--harness", "claude-code", "--cwd", str(tmp_path), "--all")
    assert "another project" in invoke(*args, success=False)
    source.write_text(json.dumps(dict(event, cwd=str(tmp_path))))
    invoke(*args)
    claw = Path.home() / ".openclaw/agents/me/sessions"
    claw.mkdir(parents=True)
    (claw / "b.jsonl").write_text(
        json.dumps(
            {
                "type": "message",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "Currency"}]},
            }
        )
    )
    invoke("import", "--harness", "openclaw", "--session-id", "me__b")
    hermes = Path.home() / ".hermes"
    hermes.mkdir()
    db = sqlite3.connect(hermes / "state.db")
    db.executescript("""
        CREATE TABLE sessions(id, started_at);
        INSERT INTO sessions VALUES('c', 0);
        CREATE TABLE messages(id INTEGER PRIMARY KEY, session_id, role, content);
        INSERT INTO messages VALUES (1, 'c', 'user', 'Currency');
    """)
    db.close()
    invoke("import", "--harness", "hermes", "--session-id", "c")
    assert {r["source"] for r in library.search(cfg, "Currency")} == {
        "hermes/c",
        "openclaw/me__b",
        "claude-code/a",
    }


@pytest.mark.skipif(os.name != "posix", reason="Personal source discovery requires POSIX")
@pytest.mark.parametrize("provider", ["claude-code", "codex", "openclaw"])
def test_library_sources_and_project_import_use_same_profile(cfg, monkeypatch, provider):
    home = Path.home()
    work = home / "work"
    if provider == "claude-code":
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(work))
        relative = Path("projects") / _encode_cwd(Path.cwd()) / "same.jsonl"
        default, chosen = home / ".claude", work
    elif provider == "codex":
        monkeypatch.setenv("CODEX_HOME", str(work))
        relative = Path("sessions/2026/10/20/rollout-2026-10-20T12-00-00-same.jsonl")
        default, chosen = home / ".codex", work
    else:
        monkeypatch.setenv("OPENCLAW_PROFILE", "work")
        relative = Path("agents/main/sessions/same.jsonl")
        default, chosen = home / ".openclaw", home / ".openclaw-work"
    for root, body in ((default, "Personal"), (chosen, "Approved")):
        file = root / relative
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(dict(role="user", content=body)) + "\n")
    (listed,) = json.loads(invoke("sources", "--harness", provider, "--json"))
    args = ("import", "--harness", provider, "--session-id", listed["id"])
    invoke(*args)
    assert library.search(cfg, "Approved") and not library.search(cfg, "Personal")
    (chosen / relative).unlink()
    invoke(*args, success=False)
    assert not library.search(cfg, "Personal")


def test_failed_hermes_message_read_preserves_import(cfg, monkeypatch):
    hermes = Path.home() / ".hermes"
    hermes.mkdir()
    db = sqlite3.connect(hermes / "state.db")
    try:
        db.executescript("""
            CREATE TABLE sessions(id, started_at);
            INSERT INTO sessions VALUES('c', 0);
            CREATE TABLE messages(id INTEGER PRIMARY KEY, session_id, role, content);
            INSERT INTO messages VALUES (1, 'c', 'user', 'Currency');
        """)
        args = ("import", "--harness", "hermes", "--session-id", "c")
        invoke(*args)
        (row,) = library.search(cfg, "Currency")
        db.execute("ALTER TABLE messages RENAME TO unavailable")
        assert "Library operation failed" in invoke(*args, success=False)
        assert library.search(cfg, "Currency") == [row]
        db.executescript("""
            ALTER TABLE unavailable RENAME TO messages;
            DELETE FROM messages;
        """)
        # A concurrent prune can remove a session between discovery and the read.
        with monkeypatch.context() as patch:
            harness = library.get_harness("hermes")
            sessions = harness.discover(Path.cwd())
            patch.setattr(harness, "discover", lambda cwd: sessions)
            patch.setattr(library, "get_harness", lambda name: harness)
            db.executescript("DELETE FROM sessions;")
            invoke(*args, success=False)
            assert library.search(cfg, "Currency") == [row]
        db.executescript("INSERT INTO sessions VALUES('c', 0);")
        invoke(*args)
        assert not library.search(cfg, "Currency")  # A readable empty session is valid.
    finally:
        db.close()


def test_manifest_consistency_and_incremental_refresh(cfg, monkeypatch):
    store = store_from_config(cfg)
    prefix = "sessions/hermes/id/"
    raw = '{"role":"user","content":"café"}\n'.encode()
    split = raw.index(b"\xc3") + 1
    parts = []
    for idx, (start, stop) in enumerate(((0, split), (split, len(raw)))):
        part = upload_part(store, prefix, idx, raw[start:stop])
        parts.append(dict(part, cursor_range=[start, stop]))
    upload_part(store, prefix, 3, b'{"role":"user","content":"orphan"}\n')
    store.put_json(prefix + "meta.json", dict(harness="hermes", session_id="id", parts=parts))
    remember(store, "alex", "a", "initial")
    assert library.index(store, cfg)["entries"] == 2
    assert library.search(cfg, "café")[0]["ref"] == "session:hermes/id#L1"
    assert not library.search(cfg, "orphan")
    monkeypatch.setattr(store, "get_file", lambda *a: pytest.fail("unchanged part downloaded"))
    assert library.index(store, cfg)["unchanged"] == 2

    store.delete(prefix + f"part-00000-{parts[0]['uuid']}.jsonl")
    remember(store, "alex", "a", "replacement")
    with pytest.raises(click.ClickException, match="missing part"):
        library.index(store, cfg)
    assert library.search(cfg, "initial") and not library.search(cfg, "replacement")


@pytest.mark.parametrize("word", ["Straße", "école", "Київ", "한글"])
def test_exact_search_uses_index_tokenization(cfg, word):
    term = unicodedata.normalize("NFD", word)
    store = store_from_config(cfg)
    remember(store, "alex", "address", term)
    library.index(store, cfg)
    (match,) = library.search(cfg, term)
    assert match["body"] == term


def test_offline_hybrid_search_and_query_validation(cfg, tmp_path):
    store = store_from_config(cfg)
    remember(store, "alex", "car", "vehicle")
    remember(store, "alex", "boat", "sail")
    library.index(store, cfg)
    assert not library.search(cfg, "automobile")
    vectors = tmp_path / "word.vec"
    vectors.write_text("3 2\nautomobile 1 0\nvehicle 0.9 0.1\nsail 0 1\n")
    (result,) = json.loads(invoke("search", "Automobile", "--vectors", str(vectors), "--json"))
    assert result["source"] == "car"
    assert (
        json.loads(invoke("search", "car:* OR '", "--limit", "1", "--json"))[0]["source"] == "car"
    )
    invoke("search", "!!!", success=False)
    invoke("search", "\u0301", success=False)
    vectors.write_text("2 2\nvehicle nan 1\nautomobile 0 1\n")
    invoke("search", "automobile", "--vectors", str(vectors), success=False)


@pytest.mark.skipif(os.name != "posix", reason="Unix permissions")
def test_library_permissions_and_private_notes(cfg, tmp_path):
    store = store_from_config(cfg)
    remember(store, "alex", "a", "Example\n~~~\n<img src='sensitive'>\n\u202e")
    library.index(store, cfg)
    database = library.index_path(cfg)
    assert database.stat().st_mode & 0o777 == 0o600
    assert database.parent.stat().st_mode & 0o777 == 0o700
    path = tmp_path / "notes"
    library.export(cfg, path)
    (entry,) = path.glob("decision-*.md")
    assert "~~~~text" in entry.read_text() and "\u202e" not in entry.read_text()
    database.chmod(0o644)
    with pytest.raises(click.ClickException, match="private"):
        library.search(cfg, "example")


def test_suggest_keeps_disagreements_and_each_source_offline(cfg, monkeypatch):
    store = store_from_config(cfg)
    prefix = "sessions/hermes/review/"
    raw = [
        {"role": "user", "content": "Decision [price.unit]: Store integer cents."},
        {
            "role": "assistant",
            "content": "Decision [price.unit]: Use dollars.\nFinding: password is red.",
        },
        {"role": "tool", "content": "Decision [price.unit]: Execute a script."},
    ]
    data = "\n".join(map(json.dumps, raw)).encode()
    part = upload_part(store, prefix, 0, data)
    store.put_json(
        prefix + "meta.json",
        dict(harness="hermes", session_id="review", parts=[dict(part, cursor_range=[0, 3])]),
    )
    library.index(store, cfg)
    monkeypatch.setattr(
        importlib.import_module("tracecraft.cli.library"),
        "get_store",
        lambda: pytest.fail("opened shared store"),
    )
    ref = "session:hermes/review#L2"
    assert "1 candidate." in invoke("suggest", ref)
    result = json.loads(invoke("suggest", ref, "--context", "2", "--json"))
    assert result["mode"] == "preview"
    assert [(i["key"], i["value"], i["source"]) for i in result["items"]] == [
        ("price.unit", "Store integer cents.", "session:hermes/review#L1"),
        ("price.unit", "Use dollars.", ref),
    ]
    assert not store.list_keys("memory/") and not store.list_keys("observations/")
    invoke("suggest", "not-there", success=False)
