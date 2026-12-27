"""Local workspace contract with controlled responders. No login or model access."""

import io
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
from unittest.mock import Mock, patch

import click
import pytest

from tracecraft import threads
from tracecraft.cli.workspace import dispatch, make_server
from tracecraft.live import LiveRuns
from tracecraft.store import store_from_config
from tracecraft.workspace_ui import JS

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


def test_stop_during_publication_prevents_the_next_call(room, monkeypatch):
    store, cfg, head = room
    publishing, release = Event(), Event()
    reply = threads.reply
    calls = []

    def delayed(*args, **kwargs):
        publishing.set()
        release.wait(5)
        return reply(*args, **kwargs)

    def respond(provider, *_):
        calls.append(provider)
        return {"body": "Completed reply"}

    monkeypatch.setattr(threads, "reply", delayed)
    with closing(LiveRuns(store, cfg, responder=respond)) as live, ThreadPoolExecutor(1) as pool:
        live.start("index", head, 2, "claude")
        try:
            assert publishing.wait(2)
            assert pool.submit(live.stop, "index").result(timeout=2)["status"] == "stopping"
        finally:
            release.set()
        assert finished(live)["status"] == "stopped"
        assert live.status("index")["completed"] == 1
        assert calls == ["claude"]


def test_stop_during_index_only_bypasses_queue_after_auth(room, monkeypatch):
    store, cfg, head = room
    started, indexing, release = Event(), Event(), Event()
    calls = []

    def respond(provider, row, cancel):
        calls.append(provider)
        started.set()
        cancel.wait(5)
        return {"body": "Too late"}

    def index(*args):
        indexing.set()
        release.wait(5)
        return {"entries": 1}

    monkeypatch.setattr("tracecraft.library.index", index)
    with closing(LiveRuns(store, cfg, responder=respond)) as live, ThreadPoolExecutor(2) as pool:
        # Invoke the actual request handler without binding a port or connecting anywhere.
        with patch("tracecraft.cli.workspace.ThreadingHTTPServer") as server:
            server.return_value.server_port = 1234
            _, url = make_server(store, cfg, live=live)
            handler = server.call_args.args[1]
        origin, token = url.split("/#token=")

        def post(action, auth=token):
            data = json.dumps(dict(action=action, id="index"))
            req = (
                f"POST /api HTTP/1.0\r\nHost: 127.0.0.1:1234\r\nOrigin: {origin}\r\n"
                f"X-Tracecraft: {auth}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(data)}\r\n\r\n{data}"
            )
            sock = Mock()
            sock.makefile.return_value = io.BytesIO(req.encode())
            response = bytearray()
            sock.sendall.side_effect = response.extend
            handler(sock, ("127.0.0.1", 4242), server.return_value)
            return int(response.split()[1])

        live.start("index", head, 3, "claude")
        assert started.wait(2)
        refresh = pool.submit(post, "index")
        try:
            assert indexing.wait(2)
            assert post("live_stop", "wrong-token") == 403
            assert live.status("index")["status"] == "running"
            assert pool.submit(post, "live_stop").result(timeout=2) == 200
            assert not refresh.done()
            assert finished(live)["status"] == "stopped"
            assert calls == ["claude"]
            assert threads.read_exchange(store, "you", "index")["head"] == head
        finally:
            release.set()
        assert refresh.result(timeout=2) == 200


def test_one_live_run_across_project_servers_until_worker_exits(room):
    store, cfg, head = room
    started, release = Event(), Event()
    calls = []

    def respond(provider, row, cancel):
        calls.append(provider)
        started.set()
        release.wait(10)
        return {"body": "Reply"}

    with (
        closing(LiveRuns(store, cfg, responder=respond)) as first,
        closing(LiveRuns(store_from_config(cfg), cfg, responder=respond)) as second,
    ):
        with patch("tracecraft.live.Thread.start", side_effect=RuntimeError("startup failed")):
            with pytest.raises(RuntimeError, match="startup failed"):
                first.start("index", head, 2, "claude")
        assert first.active is None
        first.start("index", head, 2, "claude")
        try:
            assert started.wait(2)
            other = create(store, cfg, name="other")
            with pytest.raises(click.ClickException, match="another workspace"):
                second.start("other", other["head"], 1, "codex")
            with pytest.raises(click.ClickException, match="another workspace"):
                second.start("index", head, 1, "codex")
            # A separate CLI process must also fail before it can call a provider.
            check = """
import click, json, sys
from tracecraft.live import LiveRuns
from tracecraft.store import store_from_config
cfg = json.loads(sys.argv[1])
runner = LiveRuns(store_from_config(cfg), cfg, responder=lambda *_: {"body":"duplicate"})
try:
    runner.start("index", sys.argv[2], 1, "codex")
except click.ClickException as exc:
    assert "another workspace" in str(exc)
else:
    raise AssertionError("accepted duplicate run")
finally:
    runner.close()
"""
            subprocess.run(
                [sys.executable, "-BI", "-c", check, json.dumps(cfg), head], timeout=5, check=True
            )
            first.stop("index")
            with pytest.raises(click.ClickException, match="another workspace"):
                second.start("index", head, 1, "codex")
            assert calls == ["claude"]
        finally:
            release.set()
            first.close()
        assert first.status("index")["status"] == "stopped"
        second.start("index", head, 1, "codex")
        assert finished(second)["status"] == "complete"
        assert calls == ["claude", "codex"]


@pytest.mark.skipif(shutil.which("node") is None, reason="Needs Node.js to run the workspace JS")
def test_stop_available_inside_busy_archive():
    setup = r"""
const assert = require('node:assert/strict');
const location = {hash:'#token=test'}, matchMedia = () => ({matches:false});

function node(tagName) {
  return {
    tagName, children:[], elements:{mode:{}}, classList:{contains:()=>false},
    setAttribute(){}, removeAttribute(){}, append(...c){ this.children.push(...c); },
    prepend(...c){ this.children.unshift(...c); },
    replaceChildren(...c){ this.children=c; },
    querySelectorAll(){ return this.children.filter(c => c.className !== 'live'); },
    querySelector(s){ return s === '.live' ? this.children.find(c=>c.className==='live') : node('form'); },
    remove(){ panel.children=panel.children.filter(c=>c!==this); }
  };
}
const panel=node('DIALOG'), controls=node('form');
panel.append(controls);
const document={
  body:node('body'), addEventListener(){}, createElement:node, createElementNS:node,
  querySelectorAll:s=>s==='dialog'?[panel]:[],
  getElementById:id=>id==='archive'?panel:id==='live'?null:node(id)
};
"""
    check = r"""
(async () => {
  home={live:true, threads:[]};
  job={id:'index',status:'running'};
  paintLive();
  let release;
  const refresh=run(()=>new Promise(done=>release=done),archive);
  assert.ok(busy && controls.inert);
  const banner=panel.children.find(c=>c.className==='live');
  assert.ok(banner && !banner.inert && !panel.inert);
  const button=banner.children.find(c=>c.className==='stop');
  assert.ok(button && !button.disabled);
  const calls=[];
  api=async(action,payload)=>{ calls.push([action,payload.id]); return {id:'index',status:'stopping'}; };
  await button.onclick();
  assert.deepEqual(calls,[['live_stop','index']]);
  assert.equal(job.status,'stopping');
  assert.ok(busy);
  release();
  await refresh;
  assert.ok(!busy && !controls.inert);
})().catch(err=>{ console.error(err); process.exitCode=1; });
"""
    subprocess.run(
        ["node", "-"],
        input=setup + JS.rsplit("run(refresh);", 1)[0] + check,
        text=True,
        check=True,
        timeout=5,
    )


def test_personal_library_rejects_live_runner_before_opening_server(room):
    store, cfg, _ = room
    with pytest.raises(ValueError, match="Personal library cannot run live agents"):
        make_server(store, cfg, live=Mock(), personal=Mock())
