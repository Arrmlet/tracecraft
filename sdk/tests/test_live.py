"""Local workspace contract with controlled responders. No login or model access."""

import os
import time
from contextlib import closing
from threading import Event

import click
import pytest

from tracecraft import threads
from tracecraft.cli.workspace import dispatch
from tracecraft.live import LiveRuns
from tracecraft.store import store_from_config

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Local storage requires POSIX")


@pytest.fixture
def room(tmp_path):
    cfg = dict(backend="local", bucket=str(tmp_path / "archive"), project="test", agent_id="you")
    store = store_from_config(cfg)
    row = create(store, cfg)
    return store, cfg, row["head"]


def create(store, cfg, **kw):
    params = dict(
        name="index",
        subject="Search",
        body="Which engine?",
        mode="discuss",
        participants=["claude", "codex"],
        budget=4,
    )
    return threads.create(store, cfg, **{**params, **kw})


def finished(live):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        state = live.status("index")
        if state["status"] in {"complete", "stopped", "error"}:
            return state
        time.sleep(0.01)
    pytest.fail(f"Run did not finish: {state}")


def test_manual_start_alternates_with_fresh_history_and_supports_followup(room):
    store, cfg, head = room
    calls = []

    def respond(provider, row, cancel):
        calls.append((provider, row["messages"][-1]["body"]))
        return {"body": f"Answer {len(calls)}", "model": "test-model"}

    def request(action, **data):
        return dispatch(store, cfg, dict(action=action, id="index", **data), live=live)

    assert not dispatch(store, cfg, {"action": "home"})["live"]
    with pytest.raises(click.ClickException, match="--live"):
        dispatch(
            store, cfg, dict(action="live_start", id="index", head=head, first="claude", turns=2)
        )
    with closing(LiveRuns(store, cfg, responder=respond)) as live:
        assert request("home")["live"] and request("live_status")["status"] == "idle"
        assert not calls
        request("live_start", head=head, first="claude", turns=2)
        state = finished(live)
        assert state["status"] == "complete" and state["completed"] == 2
        assert calls == [("claude", "Which engine?"), ("codex", "Answer 1")]
        row = request("show")
        assert row["head"] == state["head"]
        assert [m.get("provider") for m in row["messages"]] == [None, "claude", "codex"]
        assert [m["author"] for m in row["messages"]] == ["you", "claude", "codex"]
        assert row["messages"][1]["model"] == "test-model"
        human = request("reply", body="What about cost?", head=row["head"], provider="claude")
        assert not human["messages"][-1].get("provider")
        request("live_start", head=human["head"], first="codex", turns=1)
        assert finished(live)["status"] == "complete"
        assert calls[-1] == ("codex", "What about cost?")
        assert request("show")["status"] == "exhausted"
        assert not store.list_keys("memory/")


def test_invalid_run_never_reaches_cli(room):
    store, cfg, head = room
    calls = []
    for options in (dict(backend="s3"), dict(backend="hf"), dict(_demo_dir=True)):
        with pytest.raises(click.ClickException):
            LiveRuns(store, {**cfg, **options}, responder=lambda *args: calls.append(args))
    with closing(LiveRuns(store, cfg, responder=lambda *args: calls.append(args))) as live:
        for turns in (True, 0, -1, 5, "1"):
            with pytest.raises(click.ClickException):
                live.start("index", head, turns, "claude")
        for name, fields in [
            ("solo", dict(participants=["claude"])),
            ("long", dict(budget=12)),
            ("other", dict(participants=["you", "claude", "codex"])),
        ]:
            owner = dict(cfg, agent_id="other") if name == "other" else cfg
            row = create(store, owner, name=name, **fields)
            with pytest.raises(click.ClickException):
                live.start(name, row["head"], 7 if name == "long" else 1, "claude")
        with pytest.raises(click.ClickException):
            live.start("index", head, 1, "/bin/sh")
        with pytest.raises(click.ClickException):
            live.start("index", "stale", 1, "codex")
        assert not calls


@pytest.mark.parametrize("interrupt", ["stop", "close", "edit"])
def test_busy_workspace_and_late_output_discarded(room, interrupt):
    store, cfg, head = room
    other = create(store, cfg, name="other")
    started, release = Event(), Event()
    cancelled = []

    def respond(provider, row, cancel):
        cancelled.append(cancel)
        started.set()
        (release if interrupt == "edit" else cancel).wait(5)
        return {"body": "Discard this late result", "model": None}

    with closing(LiveRuns(store, cfg, responder=respond)) as live:
        live.start("index", head, 2, "claude")
        assert started.wait(3) and live.status("index")["active"] == "claude"
        with pytest.raises(click.ClickException):
            live.start("other", other["head"], 1, "codex")
        with pytest.raises(click.ClickException):
            live.stop("other")
        assert dispatch(store, cfg, {"action": "home"}, live=live)["active_thread"] == "index"
        for action in ("reply", "resolve"):
            with pytest.raises(click.ClickException, match="Stop"):
                dispatch(store, cfg, dict(action=action, id="index", head=head), live=live)
        if interrupt == "edit":
            head = threads.reply(store, cfg, "index", body="New information", head=head)["head"]
            release.set()
            assert finished(live)["status"] in {"error", "stopped"}
        else:
            if interrupt == "close":
                live.close()
            else:
                dispatch(store, cfg, dict(action="live_stop", id="index"), live=live)
            assert cancelled[0].wait(2) and finished(live)["status"] == "stopped"
        assert len(cancelled) == 1 and threads.show(store, "you", "index")["head"] == head


def test_provider_failure_keeps_completed_turn_and_hides_diagnostics(room):
    store, cfg, head = room

    def respond(provider, row, cancel):
        if provider == "codex":
            raise RuntimeError("private-stderr")
        return {"body": "Verified result", "model": None}

    with closing(LiveRuns(store, cfg, responder=respond)) as live:
        live.start("index", head, 3, "claude")
        state = finished(live)
        assert state["status"] == "error" and state["completed"] == 1 and state["error"]
        row = threads.show(store, "you", "index")
        assert row["remaining"] == 3 and row["messages"][-1]["body"] == "Verified result"
        assert "private-stderr" not in str((state, row))
