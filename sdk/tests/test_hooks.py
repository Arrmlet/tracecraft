"""Local, synthetic hook events only. Never inspect real host history or credentials."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import boto3
import pytest
from click.testing import CliRunner
from moto import mock_aws

from tracecraft import recording
from tracecraft.cli.hooks import hooks
from tracecraft.harness.claude_code import _encode_cwd

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX command hooks")
BUCKET = "tracecraft-hook-test"
SID = "session-abc"
FAKE_TOKEN = "AKIA" + "T" * 16


def _handler(config, event):
    handler = config[event][0]["hooks"][0]
    argv = shlex.split(handler["command"])
    assert Path(argv[0]).is_absolute()
    assert argv[1:5] == ["-I", "-m", "tracecraft.cli", "hooks"]
    return argv[5:]


@pytest.fixture(params=["claude-code", "codex"])
def host(tmp_path, monkeypatch, request):
    harness = request.param
    home = tmp_path.resolve()
    root = home / "project's tests"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("TRACECRAFT_AGENT", "untrusted")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("AWS_ENDPOINT_URL_S3", raising=False)
    profile = home / "private profile.json"
    cfg = {
        "backend": "s3",
        "bucket": BUCKET,
        "project": "demo",
        "agent_id": "recorder",
        "endpoint": "https://s3.amazonaws.com",
        "access_key": "testing",
        "secret_key": "testing",
    }
    profile.write_text(json.dumps(cfg))
    profile.chmod(0o600)
    # A conflicting working-directory profile and unrelated env override must be ignored.
    local = root / ".tracecraft.json"
    local.write_text(json.dumps(dict(cfg, project="wrong")))
    local.chmod(0o600)
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(local))
    if harness == "claude-code":
        path = home / ".claude" / "projects" / _encode_cwd(root) / f"{SID}.jsonl"
        header = {"sessionId": SID, "cwd": str(root), "type": "user"}
        initial = '{"type":"file-history-snapshot"}\n'
    else:
        path = home / ".codex/sessions/2026/01/02" / f"rollout-2026-01-02T19-00-00-{SID}.jsonl"
        header = {"type": "session_meta", "payload": {"id": SID, "cwd": str(root)}}
        initial = ""
    path.parent.mkdir(parents=True)
    path.write_text(initial + json.dumps(header) + "\n")
    event = {
        "cwd": str(root),
        "hook_event_name": "Stop",
        "session_id": SID,
        "transcript_path": str(path),
        "last_assistant_message": "event-body-excluded",
    }
    runner = CliRunner()
    args = ["config", "--root", str(root), "--harness", harness, "--profile", str(profile)]
    result = runner.invoke(hooks, args + ["--remind"])
    assert result.exit_code == 0 and "testing" not in result.output
    handlers = json.loads(result.output)["hooks"]
    stop = handlers["Stop"][0]["hooks"][0]
    assert stop["async"] is True and stop["timeout"] <= 30

    def record(payload):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        result = runner.invoke(hooks, _handler(handlers, "Stop"), input=data)
        assert result.exit_code == 0 and result.output == ""

    return SimpleNamespace(
        args=args,
        handlers=handlers,
        path=path,
        event=event,
        root=root,
        profile=profile,
        cfg=cfg,
        record=record,
        runner=runner,
        prefix=f"demo/sessions/{harness}/{SID}/",
    )


def test_exact_incremental_recording(host):
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET)
        # A newer sibling must never become the source.
        sibling = host.path.with_name(host.path.name.replace(SID, "other-session"))
        sibling.write_text("unrelated\n")
        with host.path.open("a") as stream:
            stream.write('{"message":"' + FAKE_TOKEN + '"}\n{"message":"partial')
        host.record(host.event)
        host.record(host.event)
        with host.path.open("a") as stream:
            stream.write(' row"}\n')
        host.record(host.event)
        keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET)["Contents"])
        assert len(keys) == 3 and all(k.startswith(host.prefix) for k in keys)
        meta, first, second = [s3.get_object(Bucket=BUCKET, Key=k)["Body"].read() for k in keys]
        assert json.loads(meta)["agent_id"] == "recorder"
        assert b"REDACTED:aws_access_key" in first and FAKE_TOKEN.encode() not in first
        assert b"event-body-excluded" not in first and b"unrelated" not in first
        assert second == b'{"message":"partial row"}\n'

        # Session resumes must not silently move recording into a different checkout.
        data = {"cwd": str(host.root.parent)}
        if "codex" in host.prefix:
            data = {"type": "turn_context", "payload": data}
        with host.path.open("a") as stream:
            stream.write(json.dumps(data) + "\n")
        host.record(host.event)
        assert s3.list_objects_v2(Bucket=BUCKET)["KeyCount"] == 3


def test_reject_ambiguous_events_before_bucket_access(host, monkeypatch):
    factory = Mock()
    monkeypatch.setattr(recording, "store_from_config", factory)
    for overrides in (
        {"hook_event_name": "SubagentStop"},
        {"session_id": "../escape"},
        {"session_id": None},
        {"session_id": "other"},
        {"transcript_path": None},
        {"transcript_path": str(host.profile)},
        {"cwd": str(host.root.parent)},
        {"agent_id": "subagent"},
    ):
        host.record({**host.event, **overrides})
    host.record("{")
    host.record({})
    host.path.write_text(host.path.read_text().replace(str(host.root), str(host.root.parent)))
    host.record(host.event)
    host.path.unlink()
    host.path.symlink_to(host.profile)
    host.record(host.event)
    factory.assert_not_called()


def test_refuse_retargeted_profile_and_fail_quietly_when_offline(host, monkeypatch):
    factory = Mock(side_effect=OSError("Sensitive provider details"))
    monkeypatch.setattr(recording, "store_from_config", factory)
    host.profile.write_text(json.dumps(dict(host.cfg, project="another")))
    host.record(host.event)
    factory.assert_not_called()
    host.profile.write_text(json.dumps(host.cfg))
    host.record(host.event)
    factory.assert_called_once_with(host.cfg)


def test_startup_is_fixed_and_local(host, monkeypatch):
    factory = Mock()
    monkeypatch.setattr(recording, "store_from_config", factory)
    cmd = _handler(host.handlers, "SessionStart")
    event = dict(host.event, hook_event_name="SessionStart", session_id="do not include me")
    result = host.runner.invoke(hooks, cmd, input=json.dumps(event))
    out = json.loads(result.output)["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart" and "Tracecraft" in out["additionalContext"]
    assert "include me" not in result.output and str(host.root) not in result.output
    event["cwd"] = str(host.root.parent)
    assert host.runner.invoke(hooks, cmd, input=json.dumps(event)).output == ""
    factory.assert_not_called()


def test_config_rejects_repo_or_shared_profile(host):
    plain = host.runner.invoke(hooks, host.args)
    assert set(json.loads(plain.output)["hooks"]) == {"Stop"}
    assert host.runner.invoke(hooks, host.args[:-1] + [".tracecraft.json"]).exit_code == 1
    host.profile.chmod(0o644)
    assert host.runner.invoke(hooks, host.args).exit_code == 1


def test_reject_public_or_unknown_hf_bucket(host, monkeypatch):
    cfg = dict(
        backend="hf", bucket="demo/handoff", agent_id="recorder", project="demo", hf_token="testing"
    )
    host.profile.write_text(json.dumps(cfg))
    config = json.loads(host.runner.invoke(hooks, host.args).output)
    store, mirror = Mock(), Mock()
    monkeypatch.setattr(recording, "store_from_config", lambda cfg: store)
    monkeypatch.setattr(recording, "mirror_once", mirror)
    for privacy in (False, None):
        store.bucket_privacy.return_value = privacy
        command = _handler(config["hooks"], "Stop")
        result = host.runner.invoke(hooks, command, input=json.dumps(host.event))
        assert result.exit_code == 0 and result.output == ""
    assert store.bucket_privacy.call_count == 2
    mirror.assert_not_called()


def test_hook_cannot_use_ambient_credentials(host, monkeypatch):
    for backend in ["hf", "s3"]:
        monkeypatch.setenv("HF_TOKEN", "unrelated-login")
        cfg = dict(host.cfg, backend=backend, access_key=None, secret_key=None)
        host.profile.write_text(json.dumps(cfg))
        result = host.runner.invoke(hooks, host.args)
        assert result.exit_code == 1 and "profile" in result.output
        assert "unrelated-login" not in result.output


def test_capture_hook_no_mirror_no_active_memory_overwrite(host, monkeypatch):
    config = json.loads(host.runner.invoke(hooks, host.args + ["--memory-only"]).output)
    command = _handler(config["hooks"], "Stop")
    assert command[0] == "capture"
    payload = json.dumps(host.event)

    def invoke():
        result = host.runner.invoke(hooks, command, input=payload)
        assert result.exit_code == 0 and result.output == ""

    def append(text):
        row = (
            {"type": "event_msg", "payload": {"type": "agent_message", "message": text}}
            if "codex" in host.args
            else {"type": "assistant", "message": {"role": "assistant", "content": text}}
        )
        with host.path.open("a") as stream:
            stream.write(json.dumps(row) + "\n")

    append("private placeholder\nDecision [price.unit]: Use cents for src/cart.py.")
    append("Decision [auth.key]: Use " + FAKE_TOKEN)
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET)

        def keys():
            return [i["Key"] for i in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]

        with monkeypatch.context() as patch:
            patch.setattr(recording, "store_from_config", Mock(side_effect=OSError))
            invoke()
        assert keys() == []
        invoke()
        (first,) = keys()
        assert first.startswith("demo/observations/price.unit/")
        body = s3.get_object(Bucket=BUCKET, Key=first)["Body"].read()
        assert b"private placeholder" not in body and b"cents" in body
        with monkeypatch.context() as patch:
            make_store = Mock()
            patch.setattr(recording, "store_from_config", make_store)
            invoke()
            make_store.assert_not_called()
        append("Decision [price.unit]: Use dollars for src/cart.py.")
        invoke()
        assert len(keys()) == 2 and all(k.startswith("demo/observations/") for k in keys())


def test_memory_only_keeps_independent_session_citations(host):
    from tracecraft.knowledge import candidates, consolidate
    from tracecraft.store import store_from_config

    config = json.loads(host.runner.invoke(hooks, host.args + ["--memory-only"]).output)
    command = _handler(config["hooks"], "Stop")
    harness = "codex" if "codex" in host.args else "claude-code"
    text = "Decision [price.unit]: Use cents for src/cart.py."
    row = (
        {"type": "event_msg", "payload": {"type": "agent_message", "message": text}}
        if harness == "codex"
        else {"type": "assistant", "message": {"role": "assistant", "content": text}}
    )
    template = host.path.read_text() + json.dumps(row) + "\n"
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=BUCKET)
        store = store_from_config(host.cfg)
        for sid in [SID, "session-def", SID]:
            path = host.path.with_name(host.path.name.replace(SID, sid))
            path.write_text(template.replace(SID, sid))
            event = dict(host.event, session_id=sid, transcript_path=str(path))
            assert host.runner.invoke(hooks, command, input=json.dumps(event)).exit_code == 0
        paths = store.list_keys("observations/")
        assert len(paths) == 2
        refs = {store.get_json(p)["source"] for p in paths}
        assert len(refs) == 2
        for ref in refs:
            assert ref.startswith(harness + ".") and ref.endswith(
                ".jsonl:" + str(template.count("\n"))
            )
            assert "session-" not in ref and str(host.root) not in ref
        (decision,), warnings = consolidate(store)
        assert not warnings and decision["state"] == "candidate"
        assert set(decision["sources"]) == refs and decision["source"] in refs
        assert set(candidates(store, "price.unit")[0]["sources"]) == refs
