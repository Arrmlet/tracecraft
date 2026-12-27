"""Exercise the public recovery command with isolated, synthetic projects."""

import json
import os

import pytest
from click.testing import CliRunner

from tracecraft.cli import cli
from tracecraft.config import save_config
from tracecraft.records import finish
from tracecraft.store import get_store
from tracecraft.tasks import advance

local_only = pytest.mark.skipif(os.name != "posix", reason="Local projects need POSIX.")


def run(*args):
    result = CliRunner().invoke(cli, ["resume", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.output


def no_store():
    pytest.fail("Unexpected access to the configured project")


@pytest.mark.parametrize(
    "args",
    [
        ["--task", "client", "--step", "api"],
        ["--task", "client", "--session", "codex", "example"],
        ["--task", "client", "--next-step", "ui"],
        ["--next-step", "client"],
        ["--session", "codex", "example"],
        ["--step", "api.v1", "--next-step", "API-V1"],
        ["--step", "api", "--session", "unknown", "example"],
        ["--step", "api", "--session", "codex", "../example"],
        ["--step", "api", "--session", "codex", " "],
        ["--step", "api", "--session", "codex", "id\n"],
        ["--step", "api", "--next-step", "a/b"],
        ["--step", "\x1b"],
        ["--task", ""],
        ["--budget", "0"],
        ["--budget", "65537"],
    ],
)
def test_invalid_options_before_store_access(monkeypatch, args):
    monkeypatch.setattr("tracecraft.cli.resume.get_store", no_store)
    result = CliRunner().invoke(cli, ["resume", *args])
    assert result.exit_code in (1, 2) and "Error" in result.output
    assert "\x1b" not in result.output


@pytest.fixture
def project(tmp_path, monkeypatch):
    save_config(dict(backend="local", agent_id="alex", project="shop", bucket=str(tmp_path / "db")))
    store, cfg = get_store()
    store.ensure_bucket()
    revision = dict(revision="a" * 40, dirty=False)
    monkeypatch.setattr("tracecraft.resume.checkout", lambda root: revision)
    return store, cfg, revision


@local_only
def test_list_and_inspect_blocked_task(project):
    store, cfg, _ = project
    for name, assignee, deps in (("api", "author", []), ("client", "alex", ["api"])):
        advance(
            store,
            cfg,
            name,
            "assigned",
            assignee=assignee,
            reviewer="qa",
            depends_on=deps,
            brief="Check the currency units.",
        )
    keys = store.list_keys("")
    listing = json.loads(run("--json"))
    assert listing["agent"] == "alex" and listing["truncated"] is False
    assert [(row["kind"], row["id"]) for row in listing["items"]] == [("task", "client")]
    assert "client" in run()
    item = json.loads(run("--task", "client", "--json"))
    assert item["state"] == "blocked" and item["blocked_by"] == ["api"]
    assert run("--task", "client").rstrip("\n") == item["brief"].rstrip("\n")
    assert store.list_keys("") == keys


@local_only
def test_demo_ignores_profile_and_reports_changed_decision(monkeypatch):
    monkeypatch.setenv("TRACECRAFT_CONFIG", "invalid-relative-path")
    monkeypatch.setattr("tracecraft.cli.resume.get_store", no_store)
    data = json.loads(run("--demo", "--json"))
    assert (data["kind"], data["id"], data["state"]) == ("step", "api", "verify")
    assert "memory_changed_since_handoff" in data["reasons"]
    assert data["used"] == len(data["brief"].encode()) <= data["budget"] == 768
    # Each disposable project has its own thread ID.
    for brief in (data["brief"], run("--demo")):
        assert brief.startswith("VERIFY") and len(brief.encode()) <= data["budget"]
        assert "api.units" in brief and "integer cents" in brief
        assert "Keep sending decimal dollars" not in brief


@local_only
def test_demo_respects_explicit_selectors():
    args = ["--demo", "--json"]
    task = json.loads(run(*args, "--task", "client"))
    assert task["state"] == "blocked" and task["blocked_by"] == ["contract"]
    step = json.loads(run(*args, "--step", "search", "--session", "claude-code", "september"))
    assert step["state"] == "ready" and step["session"]["manifest_ok"]


@local_only
def test_tiny_budget_keeps_diagnostics_off_stdout(capsys):
    args = ["--demo", "--budget", "1"]
    data = json.loads(run(*args, "--json"))
    assert data["brief"] == "" and data["used"] == 0 and data["reasons"]
    cli.main(["resume", *args], standalone_mode=False)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "verify" in captured.err and "--budget" in captured.err


@local_only
def test_untrusted_step_output_and_exact_utf8_budget(project):
    store, _, revision = project
    action = "Перевірити ціну €\x1b[31m\u202e"
    finish(
        store,
        "api",
        "author\nspoofed\x1b[31m\u202e",
        state="complete",
        note="Delivered",
        next_agent="alex",
        next_action=action,
        revision=revision,
    )
    args = ["--step", "api", "--next-step", "client"]
    for output in (run(*args), run(), run(*args, "--json"), run("--json")):
        assert "\x1b" not in output and "\u202e" not in output
        assert "\\u001b" in output and "\\u202e" in output
        assert "\nspoofed" not in output
    result = json.loads(run(*args, "--json", "--budget", "65536"))
    assert result["state"] == "ready" and result["budget"] == 65536
    assert result["successor"]["id"] == "client" and result["next_action"] == action
    assert result["used"] == len(result["brief"].encode())
    assert run(*args, "--budget", str(result["used"])) == result["brief"]
    checked = json.loads(run(*args, "--session", "codex", "example", "--json"))
    assert checked["state"] == "verify" and "Перевірити" not in checked["brief"]
    assert checked["session"] == dict(harness="codex", id="example", manifest_ok=False)


@pytest.mark.parametrize("truncated", [False, True])
def test_empty_or_partial_list(monkeypatch, truncated):
    monkeypatch.setattr("tracecraft.cli.resume.get_store", lambda: (None, {}))
    monkeypatch.setattr(
        "tracecraft.resume.list_work",
        lambda store, cfg: dict(agent="alex", items=[], truncated=truncated),
    )
    output = run()
    assert ("No work" in output) != truncated
    assert ("part of the project" in output) == truncated
