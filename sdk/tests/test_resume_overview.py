"""A startup overview is a read-only snapshot for one configured identity."""

import json
import os
from collections import Counter
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from tracecraft import resume, tasks
from tracecraft.config import save_config
from tracecraft.protocol import append_key, cursor_key, now_iso
from tracecraft.records import finish, remember
from tracecraft.store import get_store

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Uses local object storage")
PIN = {"revision": "b" * 40, "dirty": False}


@pytest.fixture
def project(tmp_path, monkeypatch):
    save_config(dict(backend="local", agent_id="qa", project="shop", bucket=str(tmp_path / "db")))
    store, cfg = get_store()
    store.ensure_bucket()
    monkeypatch.setattr(resume, "checkout", lambda _: PIN)
    monkeypatch.setattr(tasks, "checkout", lambda _, strict: PIN)
    return store, cfg


def message(store, text, *, sender="dev", recipient="qa", **fields):
    key = append_key(f"messages/{recipient}/", sender)
    store.put_json(
        key,
        {"from": sender, "to": recipient, "message": text, "sent_at": now_iso(), **fields},
    )
    return key


def handoff(store, name="api", **extra):
    fields = dict(
        state="complete",
        note="Delivered",
        next_agent="qa",
        next_action="Test prices 🧪",
        revision=PIN,
    )
    finish(store, name, "dev", **{**fields, **extra})


def assign(store, cfg, task="api"):
    tasks.advance(
        store,
        cfg,
        task,
        "assigned",
        assignee="dev",
        reviewer="qa",
        brief="Fix pricing",
        depends_on=[],
    )


def test_one_task_reuses_events_and_checks_evidence_and_latest_review(project, monkeypatch):
    store, qa = project
    dev = dict(qa, agent_id="dev")
    remember(store, "qa", "price", "Cents")
    assign(store, qa)
    tasks.advance(store, dev, "api", "in_progress")
    result = tasks.advance(
        store,
        dev,
        "api",
        "submitted",
        note="Fixed rounding",
        evidence="Tests passed",
        memory_keys=["price"],
    )
    message(store, "Ready for review", step="api")
    get, calls = store.get_json, Counter()

    def counted(key, **kwargs):
        calls[key] += 1
        return get(key, **kwargs)

    monkeypatch.setattr(store, "get_json", counted)
    snapshot = resume.overview(store, qa)
    assert snapshot["selection"] == "single"
    assert snapshot["state"] == "ready"
    assert snapshot["mail"][0]["message"] == "Ready for review"
    report = snapshot["report"]
    assert report["revision_check"] == "matches"
    assert report["submission_id"] == result["submission"]["id"]
    assert report["evidence"] == "Tests passed"
    assert report["submission_note"] == "Fixed rounding"
    assert report["memory"][0]["value"] == "Cents"
    assert max(calls.values()) == 1
    tasks.advance(
        store,
        qa,
        "api",
        "changes_requested",
        submission=report["submission_id"],
        note="Add tax test",
    )
    snapshot = resume.overview(store, dev, kind="task", id="API")
    assert snapshot["report"]["review"] == "Add tax test"
    assert "Add tax test" in snapshot["brief"]
    remember(store, "qa", "price", "Dollars")
    snapshot = resume.overview(store, dev)
    assert snapshot["state"] == "verify"
    assert "memory_changed_since_submission" in snapshot["reasons"]
    assert "next_action" not in snapshot["report"]


def test_unscoped_only_reads_recipient_and_broadcast_without_cursor_or_writes(project, monkeypatch):
    store, cfg = project
    key = message(store, "Private for qa", unknown="SECRET")
    broadcast = message(store, "New contract", recipient="_broadcast", sender="other_agent")
    message(store, "SECRET", recipient="_broadcast", sender="qa")
    message(store, "SECRET", recipient="other")
    store.put_json(cursor_key("qa"), {"direct": "SECRET"})
    store.put_json("messages/qa/nested/extra.json", {"message": "SECRET"})
    store.put_json("messages/qa/_reserved.json", {"message": "SECRET"})
    store.put_json("sessions/codex/private/meta.json", {"session_id": "SECRET"})
    get = store.get_json

    def read(path, *, max_bytes):
        assert path in (key, broadcast)
        return get(path, max_bytes=max_bytes)

    def reject(*args, **kwargs):
        pytest.fail("Unexpected write, transcript or checkout access")

    monkeypatch.setattr(resume, "checkout", reject)
    for method in ("get_file", "put_file", "delete", "replace_json", "put_json"):
        monkeypatch.setattr(store, method, reject)
    monkeypatch.setattr(store, "get_json", read)
    first = resume.overview(store, cfg)
    assert first == resume.overview(store, cfg)
    assert first["state"] == "empty" and first["report"] is None
    assert [m["message"] for m in first["mail"]] == ["New contract", "Private for qa"]
    assert "SECRET" not in json.dumps(first)
    assert get(cursor_key("qa")) == {"direct": "SECRET"}


def test_ambiguous_and_incomplete_lists_never_propose_an_action(project, monkeypatch):
    store, cfg = project
    handoff(store)
    handoff(store, "client")
    result = resume.overview(store, cfg)
    assert result["state"] == "select" and result["selection"] == "ambiguous"
    assert "Test prices" not in result["brief"] and result["report"] is None
    monkeypatch.setattr(resume, "_MAX_ITEMS", 1)
    result = resume.overview(store, cfg)
    assert result["selection"] == "partial" and len(result["items"]) == 1
    assert result["truncated"] and result["work_truncated"]
    assert result["report"] is None and "Test prices" not in result["brief"]


def test_scoped_overview_ignores_unrelated_work_and_stale_mail_in_brief(project):
    store, cfg = project
    handoff(store, "api.v1", revision={"revision": "a" * 40, "dirty": False})
    handoff(store, "other", next_agent="elsewhere", note="SECRET")
    store.put_json("tasks/unrelated/00000001.json", None)
    message(store, "SECRET", step="api.v10")
    message(store, "SECRET")
    message(store, "Test prices 🧪", step="API.V1")
    message(store, "touch bad\x1b[31m\nspoof", step="api-v1")
    snapshot = resume.overview(store, cfg, kind="step", id="api-v1")
    assert snapshot["state"] == "verify"
    assert snapshot["selection"] == "explicit" and len(snapshot["items"]) == 1
    assert len(snapshot["mail"]) == 2 and "SECRET" not in json.dumps(snapshot)
    assert "Test prices" not in snapshot["brief"] and "touch bad" not in snapshot["brief"]
    assert not Path("bad").exists()
    with pytest.raises(click.ClickException, match="unavailable"):
        resume.overview(store, cfg, kind="step", id="other")


def test_bounded_mail_skips_malformed_or_misaddressed_records_and_redacts(project, monkeypatch):
    store, cfg = project
    for index in range(30):
        message(store, str(index))
    message(store, "SECRET", to="wrong-agent")
    message(store, "SECRET", **{"from": "wrong-sender"})
    message(store, "SECRET", sent_at="not-a-date")
    message(store, "SECRET" * 20000)
    message(store, "SECRET" * 500)
    message(store, "sk-ant-" + "x" * 40)
    monkeypatch.setattr(resume, "_MAX_READS", 9)
    snapshot = resume.overview(store, cfg)
    assert snapshot["mail_truncated"] and not snapshot["work_truncated"]
    assert len(snapshot["mail"]) == 4
    assert snapshot["mail"][0]["redacted"]
    assert "SECRET" not in json.dumps(snapshot)
    assert "sk-ant-" not in json.dumps(snapshot)
    assert snapshot["mail"][-1]["message"] == "27"


def test_storage_errors_are_distinct_from_empty_mail(project, monkeypatch):
    store, cfg = project
    message(store, "Incoming")

    def broken(*args, **kwargs):
        raise click.ClickException("Storage unavailable")

    monkeypatch.setattr(store, "get_json", broken)
    with pytest.raises(click.ClickException, match="Storage unavailable"):
        resume.overview(store, cfg)


@pytest.mark.parametrize("identity", ["../qa", "x/y", "_broadcast", "", None])
def test_reject_unsafe_recipient_before_io(identity):
    with pytest.raises(click.ClickException):
        resume.overview(None, {"agent_id": identity})


def test_overview_preserves_plain_discovery_and_utf8_budget(project):
    from tracecraft.cli import cli

    store, _ = project
    handoff(store)
    message(store, "Incoming", step="api")
    runner = CliRunner()
    listing = json.loads(runner.invoke(cli, ["resume", "--json"]).stdout)
    assert set(listing) == {"agent", "items", "truncated"}
    for size in (1, 37, 185, 768):
        args = ["resume", "--overview", "--budget", str(size)]
        data = json.loads(runner.invoke(cli, [*args, "--json"]).stdout)
        display = runner.invoke(cli, args)
        assert display.exit_code == 0
        assert data["used"] == len(data["brief"].encode()) <= data["budget"] == size
        assert display.stdout.rstrip("\n") == data["brief"]
        assert len(display.stdout.encode()) <= size
        assert data["report"]["next_action"] == "Test prices 🧪"
    assert "Recent mail" in display.stdout and "Incoming" not in display.stdout


def test_demo_overview_handles_explicit_and_multiple_items():
    from tracecraft.cli import cli

    def demo(*args):
        result = CliRunner().invoke(cli, ["resume", "--overview", "--demo", "--json", *args])
        assert result.exit_code == 0
        return json.loads(result.stdout)

    assert demo()["selection"] == "ambiguous"
    assert demo("--task", "client")["report"]["blocked_by"] == ["contract"]
    ready = demo("--step", "search", "--session", "claude-code", "september")
    assert ready["state"] == "ready" and ready["report"]["session"]["manifest_ok"]
