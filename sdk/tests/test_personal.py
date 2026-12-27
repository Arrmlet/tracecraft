"""Browser actions and CLI commands use the same isolated, opt-in local library."""

import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from tracecraft import library, personal
from tracecraft.cli import cli, start, workspace

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Personal library requires POSIX.")


def rollout(sid, body):
    path = Path.home() / f".codex/sessions/2026/05/20/rollout-2026-05-20T12-00-00-{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        print(json.dumps({"role": "assistant", "content": body}), file=stream)
    return path


def select(app, *ids, follow=False):
    scan = app.api({"action": "discover"})
    rows = next(group["sessions"] for group in scan["groups"] if group["name"] == "codex")
    choices = {row["id"]: row["choice"] for row in rows}
    return dict(
        action="import", ticket=scan["ticket"], choices=[choices[i] for i in ids], follow=follow
    )


def invoke(*args):
    result = CliRunner().invoke(cli, list(args))
    assert result.exit_code == 0, (result.output, result.exception)
    return result.output


def test_interactive_default_is_distinct_from_help_and_pipes(monkeypatch):
    calls = []
    monkeypatch.setattr(start, "callback", lambda **options: calls.append(options))
    assert "start" in invoke()
    assert "start" in invoke("--help")
    assert not calls and not (Path.home() / ".tracecraft").exists()
    with CliRunner().isolation():
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        cli.main(args=[], standalone_mode=False)
    assert calls == [dict(directory=None, port=0, launch=True)]


def test_start_no_open_respects_local_scope_without_discovery(tmp_path, monkeypatch):
    started = []

    def fake_server(store, cfg, port, *, personal):
        assert store is personal.store and cfg is personal.cfg and port == 0
        assert store.path == tmp_path / "trial" / "personal"
        server = nullcontext()
        server.serve_forever = lambda: started.append(True)
        return server, "test-link"

    monkeypatch.setattr(workspace, "make_server", fake_server)
    monkeypatch.setattr("webbrowser.open", lambda *_: pytest.fail("Opened a real browser"))
    monkeypatch.setattr(personal, "discover", lambda *_: pytest.fail("Unexpected discovery"))
    assert "test-link" in invoke("start", "--no-open", "--directory", str(tmp_path / "trial"))
    assert started == [True]
    for args in (["--personal", "init"], ["--personal", "session"], ["--directory", "trial"]):
        assert CliRunner().invoke(cli, args).exit_code == 2


def test_discovery_only_reads_selected_sessions_and_rejects_ticket_replay(monkeypatch):
    selected = rollout("chosen", "Chosen content")
    rollout("other", "Private content")
    app = personal.Personal()
    opened = []
    original = personal._read

    def counted(name, row):
        opened.append((name, row.sid))
        return original(name, row)

    monkeypatch.setattr(personal, "_read", counted)
    assert not app.api({"action": "home"})["items"]
    scan = app.api({"action": "discover"})
    assert "content" not in json.dumps(scan) and str(Path.home()) not in json.dumps(scan)
    request = select(app, "chosen")
    index = request["choices"][0]
    for changes in (
        dict(ticket=scan["ticket"]),
        dict(ticket="forged"),
        dict(choices=[]),
        dict(choices=["../project"]),
        dict(choices=[index, index]),
        dict(choices=[index, 123456]),
        dict(choices=[False]),
        dict(choices=[-1]),
        dict(follow="yes"),
    ):
        with pytest.raises(click.ClickException):
            app.api(request | changes)
    assert not opened and not library.index_path(app.cfg).exists()
    assert app.api(request)["updated"] == 1
    with pytest.raises(click.ClickException):
        app.api(request)
    assert opened == [("codex", "chosen")]
    assert not app.api({"action": "search", "query": "Private"})["items"]
    (item,) = app.api({"action": "home"})["items"]
    assert not item["following"] and item["preview"] == "Chosen content"
    assert "preview" not in library.local_inventory(app.cfg)[0]
    assert "Chosen content" not in json.dumps(app.api({"action": "discover"}))
    refresh = select(app, "chosen")
    app.api(dict(action="forget", source="codex/chosen"))
    with pytest.raises(click.ClickException):
        app.api(refresh)
    assert not app.api({"action": "home"})["items"]
    assert "Chosen content" in selected.read_text()


def test_changed_or_corrupt_session_does_not_block_selected_neighbors():
    rollout("one", "First text")
    rollout("two", "Valid text")
    broken = rollout("broken", "Truncated")
    with broken.open("a") as stream:
        stream.write('{"role":"user"')
    app = personal.Personal()
    request = select(app, "one", "two", "broken", follow=True)
    rollout("one", "Changed during selection")
    result = app.api(request)
    assert result["updated"] == 1 and set(result["skipped"]) == {"codex/one", "codex/broken"}
    (item,) = app.api({"action": "home"})["items"]
    assert item["source"] == "codex/two" and item["following"]


def test_refresh_follows_only_live_selected_files_and_pauses():
    rollout("chosen", "First")
    app = personal.Personal()
    app.api(select(app, "chosen", follow=True))
    rollout("new", "Never requested")
    rollout("chosen", "Second")
    assert app.api({"action": "sync"})["updated"] == 1
    assert app.api({"action": "sync"})["unchanged"] == 0  # No reimport of unmodified sources.
    (item,) = app.api({"action": "home"})["items"]
    assert item["source"] == "codex/chosen" and item["entries"] == 2
    assert not personal.Personal().api({"action": "home"})["items"][0]["following"]
    assert app.api({"action": "pause"})["following"] == 0
    chosen = rollout("chosen", "After pause")
    assert not app.api({"action": "sync"})["updated"]
    assert not app.api({"action": "search", "query": "pause"})["items"]
    app.api(select(app, "chosen", follow=True))
    chosen.rename(chosen.with_suffix(".bak"))
    rollout("chosen", "Replacement")
    stopped = app.api({"action": "sync"})
    assert stopped["stopped"] == ["codex/chosen"] and stopped["following"] == 0
    assert not app.api({"action": "search", "query": "Replacement"})["items"]


def test_forget_while_refreshing_another_session_prevents_later_read(monkeypatch):
    names = {"first", "second"}
    for name in names:
        rollout(name, "Before")
    app, other = personal.Personal(), personal.Personal()
    app.api(select(app, *names, follow=True))
    for name in names:
        rollout(name, "After")
    original = personal._read
    opened = []

    def concurrent(name, row):
        assert not opened, "The second source was removed before its read"
        opened.append(row.sid)
        (remaining,) = names - {row.sid}
        other.api(dict(action="forget", source=f"codex/{remaining}"))
        return original(name, row)

    monkeypatch.setattr(personal, "_read", concurrent)
    result = app.api({"action": "sync"})
    assert result["updated"] == result["following"] == 1
    assert len(opened) == len(result["skipped"]) == 1


def test_concurrent_forget_cannot_be_undone_by_sync(monkeypatch):
    rollout("chosen", "First")
    app, other = personal.Personal(), personal.Personal()
    app.api(select(app, "chosen", follow=True))
    rollout("chosen", "Second")
    original = personal._read

    def concurrent(name, row):
        data = original(name, row)
        other.api(dict(action="forget", source="codex/chosen"))
        return data

    monkeypatch.setattr(personal, "_read", concurrent)
    assert not app.api({"action": "sync"})["following"]
    assert not app.api({"action": "home"})["items"]


def test_personal_shares_cli_index_without_inheriting_project_credentials(tmp_path, monkeypatch):
    profile = tmp_path / "profile.json"
    profile.write_text("invalid project profile")
    Path(".tracecraft.json").write_text("invalid checkout profile")
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    monkeypatch.setenv("TRACECRAFT_AGENT", "somebody-else")
    chosen = rollout("chosen", "SQLite timed out.")
    rollout("other", "Excluded")
    parent = tmp_path / "private"
    args = ("--personal", "--directory", str(parent))
    source = ("--harness", "codex")
    listed = json.loads(invoke(*args, "library", "sources", *source, "--json"))
    assert {item["id"] for item in listed} == {"chosen", "other"}
    assert str(Path.home()) not in json.dumps(listed)
    invoke(*args, "library", "import", *source, "--session-id", "chosen")
    assert not personal.Personal().api({"action": "home"})["items"]
    app = personal.Personal(parent)
    (found,) = app.api(dict(action="search", query="SQLite"))["items"]
    ref = found["ref"]
    (item,) = app.api(dict(action="read", source="codex/chosen"))["items"]
    assert item["ref"] == ref
    assert not json.loads(invoke(*args, "memory", "recall", "SQLite", "--json"))["context"]
    save = dict(action="save", key="sqlite.queue", value="Use a single SQLite writer.", ref=ref)
    with pytest.raises(click.ClickException):
        app.api(save | {"check": "forged"})
    chosen.write_text(json.dumps(dict(role="assistant", content="Retested SQLite.")))
    app.api(select(app, "chosen"))
    with pytest.raises(click.ClickException):
        app.api(save | {"check": item["check"]})
    (current,) = app.api(dict(action="lookup", ref=ref))["items"]
    assert app.api(save | {"check": current["check"]})["saved"] == save["key"]
    with pytest.raises(click.ClickException):
        app.api(save | {"check": current["check"], "value": "Overwrite"})
    recalled = json.loads(invoke(*args, "memory", "recall", "SQLite", "--json"))["context"]
    assert save["value"] in recalled and ref in recalled
    export = app.api(dict(action="export", directory=str(tmp_path / "unexpected")))
    folder = Path(export["index"]).parent
    assert folder.parent == parent / "personal" and export["notes"] == 2
    assert not (tmp_path / "unexpected").exists()
    (note,) = folder.glob("local-*.md")
    (decision,) = folder.glob("decision-*.md")
    assert note.name in decision.read_text() and "Retested" in note.read_text()
    assert "Excluded" not in note.read_text()
    assert profile.read_text() == "invalid project profile"


def test_personal_cli_requires_exact_ids_and_validates_all_before_reading(monkeypatch):
    rollout("one", "First")
    args = ["--personal", "library", "import", "--harness", "codex"]
    monkeypatch.setattr(personal, "_read", lambda *_: pytest.fail("Unexpected read"))
    for fields in (
        [],
        ["--all"],
        ["--cwd", ".", "--session-id", "one"],
        ["--session-id", "one", "--session-id", "one"],
        ["--session-id", "one", "--session-id", "missing"],
    ):
        result = CliRunner().invoke(cli, args + fields)
        assert result.exit_code in (1, 2) and "session" in result.output.lower()


def test_decision_source_survives_append_but_never_links_a_replaced_message():
    path = rollout("chosen", "Send cents")
    app = personal.Personal()
    app.api(select(app, "chosen", follow=True))
    (row,) = app.api(dict(action="read", source="codex/chosen"))["items"]
    app.api(
        dict(
            action="save",
            key="payments.unit",
            value="Use integer cents",
            ref=row["ref"],
            check=row["check"],
        )
    )
    (fact,) = app.api({"action": "home"})["decisions"]
    ref = fact["source"]
    assert ref.startswith(row["ref"] + "@")
    rollout("chosen", "More context")
    assert app.api({"action": "sync"})["updated"] == 1
    found = app.api(dict(action="lookup", ref=ref))["items"]
    assert [r["match"] for r in found] == [True, False]
    assert "Send cents" in invoke("--personal", "library", "show", ref)
    path.write_text(json.dumps(dict(role="assistant", content="Send dollars")) + "\n")
    assert app.api({"action": "sync"})["updated"] == 1
    assert library.lookup(app.cfg, row["ref"])[0]["body"] == "Send dollars"
    assert not library.lookup(app.cfg, ref)
    with pytest.raises(click.ClickException, match="changed"):
        app.api(dict(action="lookup", ref=ref))
    export = Path(app.api({"action": "export"})["index"]).parent
    (note,) = export.glob("decision-*.md")
    content = note.read_text()
    assert "Use integer cents" in content and "Source message changed" in content
    assert "[Open evidence]" not in content
    assert app.api({"action": "home"})["decisions"] == [fact]


def test_personal_home_keeps_unreviewed_candidates_out_of_saved_decisions():
    notes = Path("notes.txt")
    notes.write_text("Failure [writer.retry]: Retrying SQLite failed.\n")
    args = ("--personal", "memory")
    published = json.loads(invoke(*args, "capture", str(notes), "--publish", "--json"))
    assert published["stored"] == 1
    assert "Candidate failure" in invoke(*args, "recall", "SQLite")
    app = personal.Personal()
    assert not app.api({"action": "home"})["decisions"]
    invoke(*args, "set", "writer.retry", "Use one queue")
    (saved,) = app.api({"action": "home"})["decisions"]
    assert saved["state"] == "confirmed" and saved["value"] == "Use one queue"


def test_empty_personal_search_keeps_user_in_local_scope():
    result = invoke("--personal", "library", "search", "nonexistent")
    assert "personal library" in result and "library index" not in result


@pytest.mark.parametrize("forget", [False, True])
@pytest.mark.parametrize("visit_home", [False, True])
def test_same_file_reimport_revokes_previous_refresh(monkeypatch, forget, visit_home):
    rollout("chosen", "First")
    app, other = personal.Personal(), personal.Personal()
    app.api(select(app, "chosen", follow=True))
    if forget:
        other.api(dict(action="forget", source="codex/chosen"))
    other.api(select(other, "chosen", follow=False))
    if visit_home:
        assert not app.api({"action": "home"})["items"][0]["following"]
    rollout("chosen", "Private")
    monkeypatch.setattr(personal, "_read", lambda *_: pytest.fail("Read after reimport"))
    assert app.api({"action": "sync"})["following"] == 0
    assert not app.api(dict(action="search", query="Private"))["items"]


def test_cli_forget_and_identical_reimport_during_refresh(monkeypatch):
    import subprocess

    rollout("chosen", "First")
    app = personal.Personal()
    app.api(select(app, "chosen", follow=True))
    discover = personal.discover

    def concurrent(name):
        # The watcher has started discovery. A second process reselects the
        # same snapshot without follow, then the agent appends a new message.
        command = [sys.executable, "-BI", "-m", "tracecraft.cli", "--personal", "library"]
        args = ["--harness", "codex", "--session-id", "chosen"]
        for action in ("forget", "import"):
            subprocess.run([*command, action, *args], check=True, timeout=20)
        rollout("chosen", "Private")
        return discover(name)

    monkeypatch.setattr(personal, "discover", concurrent)
    monkeypatch.setattr(personal, "_read", lambda *_: pytest.fail("Read after revocation"))
    result = app.api({"action": "sync"})
    assert result["following"] == 0 and result["stopped"] == ["codex/chosen"]
    assert not app.api(dict(action="search", query="Private"))["items"]
    assert app.api(dict(action="search", query="First"))["items"]


def test_count_requires_current_unconsumed_choices_before_reading(monkeypatch):
    names = [f"chat-{i}" for i in range(26)]
    for name in names:
        rollout(name, "Private message")
    app = personal.Personal()
    old = select(app, names[0])
    request = select(app, *names)
    first, second, *_ = request["choices"]
    count = dict(action="count", choices=[first], ticket=request["ticket"])
    with monkeypatch.context() as patch:
        patch.setattr(personal, "_read", lambda *_: pytest.fail("Unexpected read"))
        for ticket in (old["ticket"], "forged", None):
            with pytest.raises(click.ClickException):
                app.api(dict(count, ticket=ticket))
        for ids in ([], [False], [first, first], [first, -1], ["../chat"], request["choices"]):
            with pytest.raises(click.ClickException):
                app.api(dict(count, choices=ids))
    assert app.api(dict(request, choices=[first]))["updated"] == 1
    monkeypatch.setattr(personal, "_read", lambda *_: pytest.fail("Read before validation"))
    with pytest.raises(click.ClickException):
        app.api(dict(count, choices=[second, first]))


def test_count_reads_only_selected_visible_messages_without_importing(monkeypatch):
    path = rollout("chosen", "Placeholder")
    rows = [
        dict(type="response_item", payload=dict(role="user", content="<skill>Context</skill>")),
        dict(type="event_msg", payload=dict(type="user_message", message="Private question")),
        dict(type="response_item", payload=dict(role="user", content="Private question")),
        dict(role="tool", content="Tool result"),
        dict(role="assistant", channel="analysis", content="Internal"),
        dict(role="assistant", content=[dict(type="text", text="Private answer")]),
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    rollout("other", "Not selected")
    app = personal.Personal()
    opened = []
    original = personal._read

    def tracked(name, row):
        opened.append(row.sid)
        return original(name, row)

    monkeypatch.setattr(personal, "_read", tracked)
    request = select(app, "chosen", follow=True)
    choice = request["choices"][0]
    assert not opened
    report = app.api(dict(request, action="count"))
    assert report == {"items": [{"choice": choice, "messages": 2}]}
    assert opened == ["chosen"]
    assert not library.index_path(app.cfg).exists()
    assert not app.api({"action": "home"})["items"]
    assert not app.api({"action": "sync"})["following"]
    # Counting keeps the same ticket usable and import checks the source again.
    assert app.api(request)["updated"] == 1
    assert opened == ["chosen", "chosen"]
    (item,) = app.api({"action": "home"})["items"]
    assert item["entries"] == report["items"][0]["messages"] and item["following"]


def test_count_distinguishes_empty_from_changed_and_malformed_snapshots():
    rollout("empty", "Placeholder").write_text('{"role":"tool","content":"Hidden"}\n')
    rollout("stale", "Original")
    with rollout("broken", "Partial").open("a") as stream:
        stream.write('{"role":')
    rollout("ok", "Visible")
    app = personal.Personal()
    request = select(app, "broken", "empty", "ok", "stale")
    rollout("stale", "Changed")
    report = app.api(dict(request, action="count"))
    assert report["items"] == [
        dict(choice=choice, messages=total)
        for choice, total in zip(request["choices"], (None, 0, 1, None))
    ]
    result = app.api(request)
    assert result["updated"] == 1
    assert set(result["skipped"]) == {"codex/broken", "codex/empty", "codex/stale"}


def test_discovery_reuses_only_current_counts_and_count_never_refreshes(monkeypatch):
    rollout("chat", "Original")
    app = personal.Personal()

    def scan():
        groups = app.api({"action": "discover"})["groups"]
        (row,) = next(group["sessions"] for group in groups if group["name"] == "codex")
        return row

    assert scan()["messages"] is None
    app.api(select(app, "chat"))
    before = library.local_inventory(app.cfg)
    with monkeypatch.context() as patch:
        patch.setattr(personal, "_read", lambda *_: pytest.fail("Discovery read a message"))
        row = scan()
        assert row["messages"] == 1 and not row["changed"]
        rollout("chat", "New message")
        row = scan()
        assert row["changed"] and row["messages"] is None
    request = select(app, "chat", follow=True)
    assert app.api(dict(request, action="count"))["items"][0]["messages"] == 2
    assert not app.api({"action": "sync"})["following"]
    assert library.local_inventory(app.cfg) == before
    assert not app.api(dict(action="search", query="New"))["items"]
    assert scan()["messages"] is None
