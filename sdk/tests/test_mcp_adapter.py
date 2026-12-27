"""Read-only scopes, version checks and a real MCP stdio round trip."""

import asyncio
import json
import os
import sys
import tomllib
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from tracecraft.cli import cli
from tracecraft.cli.mcp import DENIED, Scope
from tracecraft.demo import seed_fixture


def test_only_exact_authorized_records(tmp_path):
    store = seed_fixture(tmp_path)
    request_log = []

    class ReadOnly:
        def get_json(self, key):
            request_log.append(key)
            return store.get_json(key)

    scope = Scope(ReadOnly(), "reviewer", ["api"], ["api.units"])
    for step in ("other", "apiv2", "api/../other", "not-api", ""):
        assert scope.query("context", step) == DENIED
    assert scope.query("read", "memory/api/units.json") == DENIED
    assert request_log == []
    row = scope.query("context", None)["steps"][0]
    assert "note" not in row
    assert "shipped" in scope.query("read", row["handoff_ref"])["handoff"]["note"]
    fact_ref = row["facts"][0]["ref"]
    fact = scope.query("read", fact_ref)["fact"]
    assert fact["value"] == "cents" and fact["state"] == "changed_since_handoff"
    assert not any(k.startswith(("messages", "sessions", "memory/_history")) for k in request_log)
    assert Scope(store, "writer", ["api"], ["api.units"]).query("context", "api") == DENIED
    unapproved = Scope(store, "reviewer", ["api"], ["api"])
    assert unapproved.query("context", "api")["steps"][0]["facts"] == []
    assert unapproved.query("read", fact_ref) == DENIED
    doc = store.get_json("steps/api/handoff.json")
    store.put_json("steps/api/handoff.json", {**doc, "next_agent": "another-agent"})
    assert scope.query("read", fact_ref) == DENIED
    assert scope.query("read", row["handoff_ref"]) == DENIED


@pytest.mark.parametrize("operation", ["read", "recall"])
@pytest.mark.parametrize("reassign", [True, False])
def test_handoff_change_during_fact_read_expires_issued_refs(tmp_path, operation, reassign):
    store = seed_fixture(tmp_path)
    scope = Scope(store, "reviewer", ["api"], ["api.units"])
    row = scope.query("context", "api")["steps"][0]
    ref = row["facts"][0]["ref"]
    original = store.get_json
    handoff, status = "steps/api/handoff.json", "steps/api/status.json"
    before = {path: original(path) for path in (handoff, status)}

    def concurrent_read(key):
        if key == "memory/api/units.json":
            if reassign:
                for path, doc in before.items():
                    store.put_json(path, dict(doc, next_agent="another"))
            else:
                store.put_json(handoff, dict(before[handoff], note="Updated instructions"))
            store.put_json(key, dict(original(key), value="new handoff only"))
        return original(key)

    store.get_json = concurrent_read
    arg = ref if operation == "read" else ("api", "api units", [], 512)
    assert scope.query(operation, arg) == DENIED
    # Even if the old handoff returns, issue fresh references through context first.
    store.get_json = original
    for path, doc in before.items():
        store.put_json(path, doc)
    assert scope.query("read", ref) == DENIED
    assert scope.query("read", row["handoff_ref"]) == DENIED
    assert scope.query("context", "api")["steps"]
    assert scope.query("read", ref)["fact"]["value"] == "new handoff only"


def test_mcp_does_not_return_provider_errors_or_oversize_records(tmp_path):
    store = seed_fixture(tmp_path)
    scope = Scope(store, "reviewer", ["api"], [])
    key = "steps/api/handoff.json"
    store.put_json(key, {**store.get_json(key), "note": "X" * 5000})
    ref = scope.query("context", "api")["steps"][0]["handoff_ref"]
    assert scope.query("read", ref) == {"error": "result_too_large"}
    store.get_json = lambda _: (_ for _ in ()).throw(ValueError("sensitive endpoint"))
    assert scope.query("read", ref) == DENIED


@pytest.mark.parametrize(
    "args", [[], ["--step", "api"], ["--profile", "p"], ["--demo", "--step", "api"]]
)
def test_explicit_opt_in_required(args):
    res = CliRunner().invoke(cli, ["mcp", *args])
    assert res.exit_code != 0


def test_real_stdio_demo(tmp_path):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "tracecraft.cli", "mcp", "--demo"],
            cwd=tmp_path,
            env={
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                "HOME": str(tmp_path),
                "PATH": os.environ["PATH"],
                "TRACECRAFT_CONFIG": "not-valid",
            },
        )
        async with Client(server, read_timeout_seconds=10) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == {"tracecraft_context", "tracecraft_read"}
            assert all(t.annotations.read_only_hint for t in tools)
            ctx = await client.call_tool("tracecraft_context", {})
            assert ctx.structured_content == json.loads(ctx.content[0].text)
            row = ctx.structured_content["steps"][0]
            result = await client.call_tool("tracecraft_read", {"ref": row["facts"][0]["ref"]})
            assert result.structured_content["fact"]["value"] == "cents"
            rejected = await client.call_tool("tracecraft_read", {"ref": "other"})
            assert rejected.structured_content == DENIED

    asyncio.run(exercise())


@pytest.mark.parametrize("client", ["claude-code", "codex"])
def test_client_config_does_not_register_or_expose_credentials(tmp_path, monkeypatch, client):
    root = tmp_path / "checkout with spaces"
    root.mkdir()
    monkeypatch.chdir(root)
    profile = tmp_path / "reader.json"
    profile.write_text(
        json.dumps(
            {
                "backend": "s3",
                "endpoint": "https://synthetic.invalid",
                "access_key": "NO_OUTPUT",
                "secret_key": "NO_OUTPUT",
                "project": "shop",
                "bucket": "bucket",
                "agent_id": "reviewer",
            }
        )
    )
    profile.chmod(0o600)
    for name, flags in [
        ("tracecraft-demo", ["--demo"]),
        (
            "tracecraft",
            [
                "--profile",
                str(profile),
                "--root",
                str(root),
                "--step",
                "api",
                "--memory-key",
                "api.units",
            ],
        ),
    ]:
        result = CliRunner().invoke(cli, ["mcp", "--print-config", client, *flags])
        assert result.exit_code == 0, result.output
        assert "NO_OUTPUT" not in result.output
        server = (
            tomllib.loads(result.output)["mcp_servers"]
            if client == "codex"
            else json.loads(result.output)["mcpServers"]
        )[name]
        assert server["command"] == sys.executable
        assert server["args"] == ["-I", "-m", "tracecraft.cli", "mcp", *flags]
    assert not list(root.iterdir())


def test_hf_bound_reads_are_fresh_and_limit_input_bytes():
    from io import BytesIO
    from unittest.mock import Mock
    from tracecraft.hf import HF
    from tracecraft.cli.mcp import BoundedReader

    hf = HF.__new__(HF)
    hf.base = "hf://buckets/test/bucket"
    hf.project = "shop"
    hf.fs = Mock()
    hf.fs.open.side_effect = [
        BytesIO(b'{"value":"ok"}'),
        BytesIO(b" " * 65536 + b"{}"),
        FileNotFoundError(),
    ]
    reader = BoundedReader(hf)
    assert reader.get_json("memory/x.json") == {"value": "ok"}
    with pytest.raises(click.ClickException, match="exceeds read budget"):
        reader.get_json("memory/x.json")
    assert reader.get_json("memory/x.json") is None
    assert hf.fs.invalidate_cache.call_count == 3


def test_scope_rechecks_on_changed_handoff(tmp_path):
    store = seed_fixture(tmp_path)
    scope = Scope(store, "reviewer", ["api"], ["api.units"])
    row = scope.query("context", "API")["steps"][0]
    key = "steps/api/handoff.json"
    store.put_json(key, {**store.get_json(key), "note": "Replacement"})
    assert scope.query("read", row["handoff_ref"]) == DENIED
    new = scope.query("context", "api")["steps"][0]
    assert scope.query("read", new["handoff_ref"])["handoff"]["note"] == "Replacement"


@pytest.mark.parametrize("missing", ["backend", "endpoint", "access_key", "secret_key", "hf_token"])
def test_integration_profile_requires_its_own_credentials(tmp_path, monkeypatch, missing):
    root = tmp_path / "checkout"
    root.mkdir()
    profile = tmp_path / "reader.json"
    cfg = {"backend": "s3", "project": "shop", "bucket": "example", "agent_id": "reader"}
    if missing == "hf_token":
        cfg.update(backend="hf", hf_token="fake-secret")
    else:
        cfg.update(
            endpoint="https://example.invalid", access_key="fake-key", secret_key="fake-secret"
        )
    for variable in ["HF_TOKEN", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"]:
        monkeypatch.setenv(variable, "ambient-secret")
    args = [
        "mcp",
        "--profile",
        str(profile),
        "--root",
        str(root),
        "--step",
        "api",
        "--print-config",
        "codex",
    ]
    runner = CliRunner()
    profile.write_text(json.dumps(cfg))
    profile.chmod(0o600)
    assert runner.invoke(cli, args).exit_code == 0
    incomplete = cfg.copy()
    del incomplete[missing]
    for bad in [incomplete, {**cfg, missing: None}, {**cfg, missing: "  "}, {**cfg, missing: True}]:
        profile.write_text(json.dumps(bad))
        result = runner.invoke(cli, args)
        assert result.exit_code == 1 and "--profile" in result.output
        assert "secret" not in result.output and "mcp_servers" not in result.output


def test_optional_recall_never_widens_scope(tmp_path):
    store = seed_fixture(tmp_path)
    args = ("api", "api units", [], 512)
    assert Scope(store, "other", ["api"], ["api.units"]).query("recall", args) == DENIED
    assert Scope(store, "reviewer", ["api"], []).query("recall", args)["facts"] == []
    scope = Scope(store, "reviewer", ["api"], ["api.units"])
    for payload in [("other", "units", [], 512), ("api", "units", [], 99999), ("api", "", [], 512)]:
        assert scope.query("recall", payload) == DENIED
    assert scope.query("recall", ("api", "api units", [], 1))["skipped_for_budget"] == 1
    answer = scope.query("recall", args)
    assert "cents" in answer["context"] and "dollars" not in answer["context"]
    assert answer["facts"][0]["state"] == "changed_since_handoff"
    original = store.get_json

    def reassign(key):
        data = original(key)
        if key == "memory/api/units.json":
            path = "steps/api/handoff.json"
            store.put_json(path, dict(original(path), next_agent="another"))
        return data

    store.get_json = reassign
    assert scope.query("recall", args) == DENIED


def test_optional_recall_real_stdio(tmp_path):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    result = CliRunner().invoke(cli, ["mcp", "--demo", "--with-recall", "--print-config", "codex"])
    config = tomllib.loads(result.output)["mcp_servers"]["tracecraft-demo"]
    assert "tracecraft_recall" in config["enabled_tools"] and "--with-recall" in config["args"]

    async def query():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "tracecraft.cli", "mcp", "--demo", "--with-recall"],
            cwd=tmp_path,
            env={
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                "HOME": str(tmp_path),
                "PATH": os.environ["PATH"],
            },
        )
        async with Client(params, read_timeout_seconds=10) as client:
            assert set(config["enabled_tools"]) == {
                t.name for t in (await client.list_tools()).tools
            }
            data = await client.call_tool("tracecraft_recall", {"step": "api", "query": "units"})
            assert "cents" in data.structured_content["context"]

    asyncio.run(query())
