"""Offline local storage contracts, including two agents sharing one project."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import click
import pytest
from click.testing import CliRunner

from tracecraft.cli import cli
from tracecraft.config import private_profile
from tracecraft.local import Local
from tracecraft.recording import checkpoint, profile_config
from tracecraft.s3 import PreconditionFailed
from tracecraft.store import get_store

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Local storage requires POSIX")


def run(*args, agent=None):
    env = {"TRACECRAFT_AGENT": agent} if agent else {}
    result = CliRunner().invoke(cli, args, env=env)
    assert result.exit_code == 0, result.output or result.exception
    return result.output


def test_init_and_two_clients(tmp_path, monkeypatch):
    bucket = tmp_path.resolve() / "local bucket"
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "HF_TOKEN"):
        monkeypatch.setenv(key, "unused")
    run(
        "init",
        "--backend",
        "local",
        "--bucket",
        str(bucket),
        "--project",
        "shop",
        "--agent",
        "claude",
    )
    store, config = get_store()
    assert config == dict(backend="local", bucket=str(bucket), project="shop", agent_id="claude")
    assert store.path.stat().st_mode & 0o077 == 0
    assert (store.path / "agents/claude.json").stat().st_mode & 0o077 == 0
    run("memory", "set", "api.unit", "cents")
    assert run("memory", "get", "api.unit", agent="codex").strip() == "cents"
    run("claim", "api")
    run("complete", "api", "--to", "codex", "--memory-key", "api.unit")
    run("memory", "set", "api.unit", "dollars")
    assert "changed_since_handoff" in run("handoff", "show", "api", "--json", agent="codex")
    run("send", "codex", "check units")
    assert "check units" in run("inbox", "--new", agent="codex")
    assert "No new messages" in run("inbox", "--new", agent="codex")


def test_local_hook_private_profile(tmp_path, monkeypatch):
    profile = tmp_path.resolve() / "read.json"
    root = Path.cwd()
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    bucket = tmp_path.resolve() / "archive"
    run("init", "--backend", "local", "--bucket", str(bucket), "--agent", "recorder")
    cfg, destination = profile_config(profile, root)
    transcript = Path.home() / ".codex/sessions/2026/01/02/rollout-2026-01-02T19-00-00-demo.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(
        json.dumps({"type": "session_meta", "payload": {"id": "demo", "cwd": str(root)}}) + "\n"
    )
    event = dict(
        hook_event_name="Stop", cwd=str(root), session_id="demo", transcript_path=str(transcript)
    )
    checkpoint(event, "codex", root, profile, destination)
    store, _ = get_store()
    assert store.get_json("sessions/codex/demo/meta.json")["agent_id"] == "recorder"
    link = tmp_path / "link"
    link.symlink_to(bucket)
    for bad in ("relative", str(root), str(root / "archive"), str(link)):
        profile.write_text(json.dumps(dict(cfg, bucket=bad)))
        with pytest.raises(ValueError):
            private_profile(profile, root)


def test_concurrent_create_is_atomic(tmp_path):
    barrier = Barrier(8)
    key = "steps/task/claim.json"

    def attempt(index):
        store = Local(tmp_path / "bucket", "project")
        barrier.wait(timeout=5)
        try:
            store.put_json(key, {"agent": index}, if_none_match=True)
            return index
        except PreconditionFailed:
            assert isinstance(store.get_json(key)["agent"], int)
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = [i for i in pool.map(attempt, range(8)) if i is not None]
    store = Local(tmp_path / "bucket", "project")
    assert winners == [store.get_json(key)["agent"]]
    assert store.list_keys() == [key]


def test_raw_files_prefixes_and_limits(tmp_path):
    store = Local(tmp_path, "space")
    assert store.list_keys() == []
    assert not store.exists("missing/key")
    assert store.get_json("missing/key") is None
    store.delete("missing/key")
    keys = ["memory/key", "memory/KEY", "memory/ke%79", "memory/鍵", "other"]
    for key in keys:
        store.put_json(key, key)
    assert store.list_keys() == sorted(keys)
    assert all(store.get_json(key) == key for key in keys)
    assert Local(tmp_path, "SPACE").list_keys() == []
    assert store.list_keys("memory/", start_after="memory/key") == ["memory/鍵"]
    assert store.list_keys("memory/ke") == ["memory/ke%79", "memory/key"]
    detail = store.list_keys("memory/key", detail=True)[0]
    assert detail["key"] == "memory/key" and detail["last_modified"]
    assert store.get_json("memory/key", max_bytes=detail["size"]) == "memory/key"
    with pytest.raises(ValueError, match="budget"):
        store.get_json("memory/key", max_bytes=detail["size"] - 1)
    raw, result = tmp_path / "raw", tmp_path / "result"
    raw.write_bytes(bytes(range(256)))
    store.put_file("part", raw)
    store.get_file("part", result)
    assert result.read_bytes() == raw.read_bytes()
    store.delete("part")
    assert not store.exists("part")


def test_local_unsafe_paths_and_directories(tmp_path):
    store = Local(tmp_path, "space")
    with pytest.raises(click.ClickException):
        Local("relative", "space")
    for key in ("", "/absolute", ".", "..", "nested/../escape", "a//b", "x\\y"):
        with pytest.raises(click.ClickException):
            store.put_json(key, {})
        with pytest.raises(click.ClickException):
            Local(tmp_path, key)
    store.ensure_bucket()
    outside = tmp_path / "data"
    outside.write_text("{}")
    (store.path / "link").symlink_to(tmp_path)
    (store.path / "leaf").symlink_to(outside)
    assert store.list_keys() == []
    for key in ("link/data", "leaf"):
        with pytest.raises(click.ClickException):
            store.put_json(key, {"changed": True})
        with pytest.raises(click.ClickException):
            store.get_json(key)
        with pytest.raises(click.ClickException):
            store.delete(key)
    assert outside.read_text() == "{}"
    store.path.chmod(0o755)
    with pytest.raises(click.ClickException, match="private"):
        store.put_json("unsafe", {})


def test_compare_full_existing_object(tmp_path):
    store = Local(tmp_path, "project")
    key = "memory/price.json"
    old = {"version": "v1", "value": "cents", "meta": {"checked": True}}
    new = {"version": "v2", "value": "dollars"}
    with pytest.raises(PreconditionFailed):
        store.replace_json(key, new, expected=old)
    assert not store.path.exists()
    store.put_json(key, old)
    for stale in (None, dict(old, value="dollars"), dict(old, meta={"checked": 1})):
        with pytest.raises(PreconditionFailed):
            store.replace_json(key, new, expected=stale)
        assert store.get_json(key) == old
    store.replace_json(key, new, expected=dict(reversed(old.items())))
    assert store.get_json(key) == new
    with pytest.raises(PreconditionFailed):
        store.replace_json(key, old, expected=old)
    assert store.get_json(key) == new
    store.delete(key)
    with pytest.raises(PreconditionFailed):
        store.replace_json(key, new, expected=old)
    assert store.list_keys() == []


def test_concurrent_replacements_have_one_winner(tmp_path):
    store = Local(tmp_path, "project")
    key = "memory/price.json"
    expected = {"version": "v1", "value": "cents"}
    store.put_json(key, expected)
    barrier = Barrier(8)

    def attempt(index):
        candidate = {"version": "v2", "value": str(index)}
        client = Local(tmp_path, "project")
        barrier.wait(timeout=5)
        try:
            client.replace_json(key, candidate, expected=expected)
            return candidate
        except PreconditionFailed:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = [v for v in pool.map(attempt, range(8)) if v is not None]
    assert winners == [store.get_json(key)]
    assert store.list_keys() == [key]


def test_normal_writes_share_compare_lock(tmp_path, monkeypatch):
    store = Local(tmp_path, "project")
    other = Local(tmp_path, "project")
    key = "memory/price.json"
    old = {"version": "v1"}
    later = {"version": "v3"}
    store.put_json(key, old)
    barrier = Barrier(2)
    check = store._check_expected

    def pause_after_check(key, expected):
        check(key, expected)
        barrier.wait(timeout=5)
        barrier.wait(timeout=5)

    monkeypatch.setattr(store, "_check_expected", pause_after_check)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replacing = pool.submit(store.replace_json, key, {"version": "v2"}, expected=old)
        barrier.wait(timeout=5)
        writing = pool.submit(other.put_json, key, later)
        try:
            with pytest.raises(TimeoutError):
                writing.result(timeout=0.1)
            assert other.get_json(key) == old
        finally:
            barrier.wait(timeout=5)
        replacing.result(timeout=5)
        writing.result(timeout=5)
    assert store.get_json(key) == later


@pytest.mark.parametrize(
    "value,source",
    [("x" * 65536, ""), ("small", "é" * 11000), ("🥑" * 5500, "doc")],
    ids=["ascii", "source", "escaped"],
)
def test_memory_rejects_oversized_json_before_any_write(tmp_path, value, source):
    run("init", "--backend", "local", "--bucket", str(tmp_path))
    run("memory", "set", "price", "cents")
    store, _ = get_store()
    before = store.list_keys("memory/")
    res = CliRunner().invoke(cli, ["memory", "set", "price", value, "--source", source])
    assert res.exit_code == 1 and "64 KiB" in res.output
    assert store.list_keys("memory/") == before
    assert run("memory", "get", "price").strip() == "cents"
    run("memory", "set", "price", "dollars")


def test_memory_budget_includes_history_key(tmp_path):
    from tracecraft.records import remember

    store = Local(tmp_path, "project")
    with pytest.raises(click.ClickException, match="64 KiB"):
        remember(store, "agent", "k" * 120, "x" * 65300)
    assert store.list_keys("memory/") == []


def test_versioned_repair_of_legacy_oversize_memory(tmp_path):
    run("init", "--backend", "local", "--bucket", str(tmp_path))
    store, _ = get_store()
    store.put_json("memory/price.json", {"version": "v1", "value": "x" * 65536})
    run("memory", "set", "price", "cents", "--if-version", "v1")
    assert run("memory", "get", "price").strip() == "cents"
