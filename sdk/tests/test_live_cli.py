"""Offline subprocess contracts for the two subscription CLI adapters."""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from tracecraft.live import ProviderError, _run, respond

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Live workspaces require POSIX")

ROW = dict(
    subject="Local index",
    mode="discuss",
    owner="you",
    messages=[
        dict(author="you", body="Résumé?\n--flag", evidence=["ref:1"]),
        dict(author="claude", body="Try SQLite", evidence=[]),
    ],
)

# Log environment names only. No ambient CLI, login, or network is needed.
FAKE = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

exe = Path(__file__)
scenario = exe.with_name("scenario").read_text()
args = sys.argv[1:]
call = dict(args=args, payload=sys.stdin.buffer.read().decode(), env=list(os.environ), cwd=os.getcwd())
with exe.with_name("calls").open("a") as log:
    print(json.dumps(call), file=log)
if args == ["auth", "status", "--json"]:
    method = "api_key" if scenario == "key" else "claude.ai"
    print(json.dumps(dict(loggedIn=scenario != "signed-out", authMethod=method)))
elif args == ["login", "status"]:
    method = "an API key" if scenario == "key" else "ChatGPT"
    prefix = "Not logged in using " if scenario == "signed-out" else "Logged in using "
    print(prefix + method, file=sys.stderr)
elif scenario == "quota":
    sys.exit("rate limit: private diagnostic")
elif scenario == "bad":
    print("private diagnostic")
elif exe.name == "claude":
    print(json.dumps(dict(subtype="success", result=" OK\r\n\tNext ", modelUsage={"model-a": {}})))
else:
    print("ignore stdout")
    Path(args[args.index("--output-last-message")+1]).write_bytes(b" OK\r\n\tNext ")
"""


@pytest.fixture(params=["claude", "codex"])
def cli(tmp_path, monkeypatch, request):
    provider = request.param
    exe = tmp_path / provider
    exe.write_text(FAKE)
    exe.chmod(0o700)
    (tmp_path / "python3").symlink_to(sys.executable)
    monkeypatch.setenv("PATH", str(tmp_path))
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY", "HF_TOKEN"):
        monkeypatch.setenv(key, "fake")
    return provider


def calls(tmp_path):
    return [json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]


def test_only_selected_thread_sent_to_authenticated_cli(cli, tmp_path):
    (tmp_path / "scenario").write_text("ok")
    answer = respond(cli, dict(ROW, internal="private metadata"), Event())
    assert answer == {"body": "OK\n    Next", "model": "model-a" if cli == "claude" else None}
    auth, generation = calls(tmp_path)
    assert not auth["payload"]
    assert json.loads(generation["payload"].splitlines()[-1]) == ROW
    for call in (auth, generation):
        assert "private metadata" not in call["payload"]
        assert "SQLite" not in str(call["args"])
        assert not set(call["env"]).intersection(
            {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY", "HF_TOKEN"}
        )
        assert not Path(call["cwd"]).exists()
    args = generation["args"]
    if cli == "claude":
        assert "--no-session-persistence" in args and "--strict-mcp-config" in args
        assert args[args.index("--tools") + 1] == ""
    else:
        assert "--ephemeral" in args and "--ignore-user-config" in args
        assert args[args.index("--sandbox") + 1] == "read-only" and args[-1] == "-"


@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("signed-out", "subscription login"),
        ("key", "subscription login"),
        ("quota", "usage limit"),
        ("bad", "final answer"),
    ],
)
def test_login_guard_and_sanitized_failures(cli, tmp_path, scenario, expected):
    (tmp_path / "scenario").write_text(scenario)
    with pytest.raises(ProviderError, match=expected) as exc:
        respond(cli, ROW, Event())
    assert "private diagnostic" not in str(exc.value)
    if scenario in {"key", "signed-out"}:
        [auth] = calls(tmp_path)
        assert not auth["payload"]


@pytest.mark.parametrize("stop", [True, False], ids=["cancel", "timeout"])
def test_interrupted_child_is_reaped(tmp_path, stop):
    cancel = Event()
    script = (
        "import os,time,pathlib; pathlib.Path('pid').write_text(str(os.getpid())); time.sleep(10)"
    )
    cmd = [sys.executable, "-I", "-S", "-c", script]
    pid = tmp_path / "pid"
    with ThreadPoolExecutor(1) as executor:
        task = executor.submit(_run, cmd, tmp_path, {}, b"", cancel, 5 if stop else 1)
        if stop:
            until = time.monotonic() + 3
            while not (pid.exists() and pid.stat().st_size) and time.monotonic() < until:
                time.sleep(0.01)
            cancel.set()
        with pytest.raises(ProviderError, match="stopped" if stop else "timed out"):
            task.result(timeout=4)
    child = int(pid.read_text())
    with pytest.raises(ChildProcessError):
        os.waitpid(child, os.WNOHANG)


def test_slow_cli_receives_the_entire_thread_and_eof(tmp_path):
    script = "import sys, time; time.sleep(0.35); print(len(sys.stdin.buffer.read()))"
    cmd = [sys.executable, "-I", "-S", "-c", script]
    payload = b"z" * 140_000
    code, out, _ = _run(cmd, tmp_path, {}, payload, Event(), 5)
    assert code == 0 and int(out) == len(payload)


def test_fast_process_cannot_bypass_diagnostic_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("tracecraft.live._MAX_OUTPUT", 64)
    cmd = [sys.executable, "-I", "-S", "-c", "import sys; sys.stderr.write('x' * 65)"]
    with pytest.raises(ProviderError, match="output limit"):
        _run(cmd, tmp_path, {}, b"", Event(), 5)
