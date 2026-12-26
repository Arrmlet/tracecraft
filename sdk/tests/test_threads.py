"""Cross-client round trips, adversarial histories and independent MCP processes."""

import asyncio
import json
import os
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import boto3
import click
import pytest
from click.testing import CliRunner
from moto import mock_aws

from tracecraft import threads
from tracecraft.cli import cli
from tracecraft.cli.mcp import DENIED
from tracecraft.cli.workspace import demo_project, dispatch
from tracecraft.library import index
from tracecraft.records import remember
from tracecraft.store import get_store, store_from_config


@pytest.fixture
def project(tmp_path, monkeypatch):
    profile = (tmp_path / "profile.json").resolve()
    cfg = dict(
        agent_id="lead", backend="local", project="test", bucket=str(tmp_path.resolve() / "archive")
    )
    profile.write_text(json.dumps(cfg))
    profile.chmod(0o600)
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    return get_store()


def run(agent, *args, err=None):
    result = CliRunner().invoke(cli, args, env={"TRACECRAFT_AGENT": agent})
    if err:
        assert result.exit_code and err.lower() in result.output.lower(), (
            result.output,
            result.exception,
        )
        return
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.output) if "--json" in args else result.output


def begin(store, cfg, **options):
    return threads.create(
        store,
        cfg,
        **dict(
            dict(
                name="design",
                mode="discuss",
                subject="Storage",
                body="Which index?",
                participants=["claude", "codex"],
                budget=2,
            ),
            **options,
        ),
    )


def test_two_agents_and_owner(project):
    store, cfg = project
    first = run(
        "lead",
        "thread",
        "start",
        "discuss",
        "Storage",
        "--body",
        "Which index?",
        "--to",
        "claude",
        "--to",
        "codex",
        "--id",
        "design",
        "--budget",
        "2",
        "--json",
    )
    assert run("other", "thread", "list", "--json") == []
    run("other", "thread", "show", "design", err="unavailable")
    reply = ["thread", "reply", "design"]
    second = run(
        "claude",
        *reply,
        "Finding: FTS5 is available.",
        "--evidence",
        "tests/search.py",
        "--head",
        first["head"],
        "--json",
    )
    run("codex", *reply, "Race", "--head", first["head"], err="changed")
    latest = run(
        "codex", *reply, "Decision [search.db]: Use SQLite.", "--head", second["head"], "--json"
    )
    assert latest["status"] == "exhausted"
    run("lead", *reply, "Extra", "--head", latest["head"], err="out of replies")
    full = run("lead", "thread", "show", "design", "--json")
    assert full["messages"][1]["evidence"] == ["tests/search.py"]
    assert full["suggestions"][1]["source"] == f"thread:design#{latest['head']}"
    assert not store.list_keys("memory/") and not store.list_keys("observations/")
    approve = ["thread", "resolve", "design", "search.db", "Use SQLite.", "--head", latest["head"]]
    run("claude", *approve, err="owner")
    row = run("lead", *approve, "--json")
    assert row["resolution"]["current"]
    memory = store.get_json("memory/search/db.json")
    assert memory["source"] == f"thread:design#{row['head']}"
    assert "Use SQLite." in run("new", "memory", "recall", "SQLite")
    run("lead", *approve, err="changed")
    assert not run("lead", "thread", "list", "--open", "--json")
    remember(store, "lead", "search.db", "Postgres")
    assert not threads.show(store, "lead", "design")["resolution"]["current"]
    assert store.get_json("memory/search/db.json")["value"] == "Postgres"
    assert not store.list_keys("messages/")


@pytest.mark.parametrize(
    "change",
    [
        {"name": "../unsafe"},
        {"participants": ["lead"]},
        {"participants": ["qa", "QA"]},
        {"budget": 0},
        {"budget": True},
        {"budget": 25},
        {"mode": "ask"},
        {"mode": "review"},
        {"evidence": ["password: secret"]},
        {"subject": "bad\x1b"},
        {"body": "X" * 2049},
    ],
)
def test_invalid_turn_creates_nothing(project, change):
    store, cfg = project
    with pytest.raises(click.ClickException):
        begin(store, cfg, **change)
    assert store.list_keys() == []


def test_conflicting_replies_and_tamper_detection(project):
    store, cfg = project
    head = begin(store, cfg, budget=1)["head"]
    gate = Barrier(2)

    def respond(agent):
        gate.wait(timeout=3)
        try:
            threads.reply(store, dict(cfg, agent_id=agent), "design", head=head, body="Approved")
            return agent
        except click.ClickException as exc:
            assert "changed" in str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(filter(None, pool.map(respond, ["claude", "codex"])))
    assert winners == [threads.show(store, "lead", "design")["messages"][-1]["author"]]
    path = "threads/design/000.json"
    store.put_json(path, dict(store.get_json(path), subject="Something different"))
    with pytest.raises(click.ClickException, match="diverged"):
        threads.show(store, "lead", "design")


def test_interrupted_publication_and_explicit_replacement(project, monkeypatch):
    store, cfg = project
    remember(store, "lead", "unit", "dollars")
    old = store.get_json("memory/unit.json")
    row = begin(store, cfg)
    params = dict(key="unit", value="cents", head=row["head"])
    for args in ({}, {"replace": True, "version": "stale"}):
        with pytest.raises(click.ClickException, match="version"):
            threads.resolve(store, cfg, "design", **params, **args)
    with monkeypatch.context() as mp:

        def interrupted(*a, **kw):
            raise OSError("failed")

        mp.setattr(threads, "remember", interrupted)
        with pytest.raises(click.ClickException, match="Thread closed"):
            threads.resolve(store, cfg, "design", replace=True, version=old["version"], **params)
    assert not threads.show(store, "lead", "design")["resolution"]["current"]
    assert store.get_json("memory/unit.json") == old
    row = begin(store, cfg, name="other")
    result = threads.resolve(
        store, cfg, "other", replace=True, version=old["version"], **dict(params, head=row["head"])
    )
    assert result["resolution"]["current"]


def test_private_hf_and_fork_detection(project, monkeypatch):
    store, cfg = project
    cfg["backend"] = "hf"
    monkeypatch.setattr(store, "bucket_privacy", lambda: False, raising=False)
    with pytest.raises(click.ClickException, match="private"):
        begin(store, cfg)
    monkeypatch.setattr(store, "bucket_privacy", lambda: True)
    begin(store, cfg)
    (path,) = store.list_keys("threads/")
    store.put_json("threads/design/000-" + "0" * 32 + ".json", store.get_json(path))
    with pytest.raises(click.ClickException, match="Competing"):
        threads.list_threads(store, "lead")


def test_hf_duplicate_start_preserves_thread_and_index(project, monkeypatch):
    store, cfg = project
    cfg["backend"] = "hf"
    monkeypatch.setattr(store, "bucket_privacy", lambda: True, raising=False)
    begin(store, cfg, name="design-more")
    head = begin(store, cfg)["head"]
    before = store.list_keys("threads/design/")
    with pytest.raises(click.ClickException, match="already exists"):
        begin(store, cfg)
    assert store.list_keys("threads/design/") == before
    assert threads.show(store, "lead", "design")["head"] == head
    assert index(store, cfg)["updated"] == 2


@mock_aws
def test_s3_round_trip(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    cfg = dict(
        backend="s3",
        agent_id="lead",
        bucket="test-threads",
        project="api",
        endpoint=None,
        access_key="test",
        secret_key="test",
    )
    boto3.client("s3").create_bucket(Bucket=cfg["bucket"])
    store = store_from_config(cfg)
    row = begin(store, cfg, mode="review", evidence=["commit:123"])
    with pytest.raises(click.ClickException, match="changed"):
        begin(store, cfg)
    reviewer = dict(cfg, agent_id="codex")
    row = threads.reply(
        store_from_config(reviewer), reviewer, "design", head=row["head"], body="Use FTS"
    )
    row = threads.resolve(store, cfg, "design", key="search", value="FTS", head=row["head"])
    assert row["resolution"]["current"] and store.get_json("memory/search.json")["value"] == "FTS"


def test_wake_once(project, monkeypatch):
    store, cfg = project
    begin(store, cfg, budget=1)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "do-not-forward")
    args = ["thread", "listen", "design", "--json", "--", sys.executable, "-c"]
    code = "import sys,json,os; assert 'AWS_SECRET_ACCESS_KEY' not in os.environ; print(json.load(sys.stdin)['subject'])"
    run("other", *args, code, err="unavailable")
    run("lead", *args, code, err="No new turn")
    run("claude", *args, "raise SystemExit(2)", err="failed")
    result = run("claude", *args, code)
    assert result["messages"][-1]["body"] == "Storage"
    run("codex", *args, code, err="closed")


def test_workspace_demo_and_human_moderation(tmp_path):
    store, cfg = demo_project(tmp_path)

    def api(action, **fields):
        return dispatch(store, cfg, dict(action=action, **fields))

    assert api("home")["threads"] and not (Path.home() / ".tracecraft").exists()
    assert api("lookup", ref=api("search", query="SQLite")["results"][0]["ref"])["results"]
    row = api(
        "create",
        mode="ask",
        participants=["other"],
        subject="Review",
        body="Anything?",
        budget=1,
        agent="other",
    )
    assert row["owner"] == cfg["agent_id"]
    row = api("reply", id=row["id"], body="Finding: Use cents.", head=row["head"])
    assert row["status"] == "exhausted" and row["suggestions"]
    row = api("resolve", id=row["id"], key="test", value="cents", head=row["head"])
    assert api("show", id=row["id"])["resolution"]["current"]
    assert api("index")["entries"]
    with pytest.raises(ValueError):
        api("listen", command="bad")


@pytest.mark.parametrize("writes", [True, False])
def test_real_thread_mcp_stdio(project, writes):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    store, cfg = project
    first = begin(store, cfg)
    begin(store, cfg, name="hidden")
    index(store, cfg)
    args = ["thread", "mcp", "--profile", os.environ["TRACECRAFT_CONFIG"], "--thread", "design"]
    if writes:
        args.extend(["--allow-replies", "--with-library"])
    command = tomllib.loads(run("other", *args, "--print-config", "codex"))["mcp_servers"][
        "tracecraft-threads"
    ]
    claude = json.loads(run("other", *args, "--print-config", "claude-code"))["mcpServers"][
        "tracecraft-threads"
    ]
    assert command["args"] == claude["args"]

    async def run_client():
        env = dict(
            PATH=os.environ["PATH"],
            HOME=str(Path.home()),
            PYTHONPATH=str(Path(__file__).resolve().parents[1]),
            TRACECRAFT_AGENT="other",
        )
        server = StdioServerParameters(
            command=sys.executable, args=command["args"][1:], env=env, cwd=Path.cwd()
        )
        async with Client(server, read_timeout_seconds=15) as client:
            tools = {
                t.name: t.annotations.read_only_hint for t in (await client.list_tools()).tools
            }
            assert set(tools) == set(command["enabled_tools"])
            assert tools["tracecraft_thread"]

            async def call(name, **fields):
                return (await client.call_tool(name, fields)).structured_content

            assert await call("tracecraft_thread", thread="hidden") == DENIED
            req = dict(thread="design", head=first["head"], body="reply")
            if writes:
                assert not tools["tracecraft_reply"]
                assert await call("tracecraft_reply", **req) == DENIED
            row = await call("tracecraft_thread", thread="design")
            assert row["head"] == first["head"] and not row["next_offset"]
            if writes:
                assert (await call("tracecraft_reply", **req))["remaining"] == 1
                assert await call("tracecraft_reply", **req) == DENIED
                assert (await call("tracecraft_search", query="storage"))["snapshot"]
            else:
                assert len(tools) == 1

    asyncio.run(run_client())
    assert not store.list_keys("memory/") and not store.list_keys("messages/")


def test_workspace_large_memory_and_damaged_thread(project):
    store, cfg = project
    for n in range(257):
        store.put_json(f"memory/key{n}.json", {"value": str(n)})
    begin(store, cfg)
    store.put_json("threads/unrelated/000.json", {"type": "bad"})
    home = dispatch(store, cfg, dict(action="home"))
    assert len(home["decisions"]) == 257
    assert home["warnings"] and [row["id"] for row in home["threads"]] == ["design"]


def test_late_correction_survives_publication_race(project, monkeypatch):
    store, cfg = project
    row = begin(store, cfg)
    remember(store, "lead", "search", "legacy")
    path = "memory/search.json"
    old = store.get_json(path)
    original = store.put_json

    def correction(key, doc, **kw):
        original(key, doc, **kw)
        if key.startswith("memory/_history/"):
            original(path, {"value": "newer", "version": "next"})

    monkeypatch.setattr(store, "put_json", correction)
    with pytest.raises(click.ClickException, match="Thread closed"):
        threads.resolve(
            store,
            cfg,
            "design",
            head=row["head"],
            key="search",
            value="FTS",
            replace=True,
            version=old["version"],
        )
    assert store.get_json(path)["value"] == "newer"
    assert not threads.show(store, "lead", "design")["resolution"]["current"]


@mock_aws
def test_s3_replace_detects_edit_after_get(monkeypatch):
    from tracecraft.s3 import PreconditionFailed

    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    cfg = dict(
        backend="s3",
        agent_id="lead",
        bucket="test-replace",
        project="api",
        endpoint=None,
        access_key="test",
        secret_key="test",
    )
    boto3.client("s3").create_bucket(Bucket=cfg["bucket"])
    store = store_from_config(cfg)
    old = {"version": "original"}
    store.put_json("memory/index.json", old)
    original = store.put_json

    def racing_put(key, data, **kw):
        original(key, {"version": "newer"})
        assert kw.get("if_match")
        original(key, data, **kw)

    monkeypatch.setattr(store, "put_json", racing_put)
    with pytest.raises(PreconditionFailed):
        store.replace_json("memory/index.json", {"version": "stale"}, expected=old)
    assert store.get_json("memory/index.json") == {"version": "newer"}
