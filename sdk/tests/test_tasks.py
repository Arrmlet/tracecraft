"""Independent clients see the same delegated work and cannot approve a stale submission."""

import json
import subprocess
from pathlib import Path

import boto3
import click
import pytest
from click.testing import CliRunner
from moto import mock_aws

from tracecraft.cli.task import task
from tracecraft.records import remember
from tracecraft.store import get_store
from tracecraft.tasks import advance, show

ASSIGN = ("--to", "dev", "--reviewer", "qa", "--brief", "Use cents")
SUBMIT = ("submit", "api", "--note", "Updated wire format", "--evidence", "10 tests passed")


@pytest.fixture
def project(tmp_path, monkeypatch):
    profile = tmp_path / "profile.json"
    cfg = {
        "backend": "s3",
        "endpoint": None,
        "bucket": "delegation-tests",
        "project": "shop",
        "agent_id": "lead",
        "access_key": "testing",
        "secret_key": "testing",
    }
    profile.write_text(json.dumps(cfg))
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=cfg["bucket"])
        yield get_store()[0]


def run(actor, *args, error=None):
    res = CliRunner().invoke(task, [*args, "--json"], env={"TRACECRAFT_AGENT": actor})
    if error:
        assert res.exit_code in (1, 2) and error.lower() in res.output.lower(), (
            res.output,
            res.exception,
        )
        return
    assert res.exit_code == 0, (res.output, res.exception)
    return json.loads(res.output)


def review(sid, *flags, actor="qa", error=None):
    return run(
        actor,
        "review",
        "api",
        "--submission",
        sid,
        *flags,
        "--note",
        "Checked contract",
        error=error,
    )


def start():
    run("lead", "delegate", "api", *ASSIGN)
    run("dev", "start", "api")


def test_cross_agent_dependency_gate_and_corrections(project):
    project.put_json("messages/dev/unread.json", {"message": "read later"})
    remember(project, "lead", "api.unit", "dollars")
    start()
    run("lead", "delegate", "client", *ASSIGN, "--depends-on", "API")
    run("dev", "start", "client", error="blocked")
    v1 = run("dev", *SUBMIT, "--memory-key", "api.unit")["submission"]["id"]
    assert [t["task"] for t in run("qa", "list", "--for-agent", "qa")] == ["api"]
    assert run("qa", "show", "client")["blocked_by"] == ["api"]
    run("dev", "start", "client", error="blocked")

    remember(project, "lead", "api.unit", "cents")
    row = run("qa", "show", "api")
    assert row["changed_keys"] == ["api.unit"]
    assert row["submission"]["id"] == v1
    review(v1, "--approve", error="changed")
    assert review(v1, "--request-changes")["next_agent"] == "dev"
    v2 = run("dev", *SUBMIT, "--memory-key", "api.unit")["submission"]["id"]
    assert v1 != v2
    review(v1, "--approve", error="stale")
    assert review(v2, "--approve")["status"] == "approved"
    assert not run("qa", "list", "--for-agent", "qa")
    assert run("dev", "start", "client")["status"] == "in_progress"
    run("lead", "delegate", "adapter", *ASSIGN, "--depends-on", "api")
    run("dev", "start", "adapter")
    adapter = run("dev", "submit", "adapter", "--note", "Pass", "--evidence", "Test")
    run(
        "qa",
        "review",
        "adapter",
        "--submission",
        adapter["submission"]["id"],
        "--approve",
        "--note",
        "Confirmed",
    )
    run("lead", "delegate", "web", *ASSIGN, "--depends-on", "adapter")
    assert run("lead", "show", "web")["blocked_by"] == []
    assert len(project.list_keys("tasks/api/")) == 6
    assert project.list_keys("messages/") == ["messages/dev/unread.json"]
    assert not project.list_keys("steps/")

    # A correction after approval must surface before a dependent submits.
    remember(project, "lead", "api.unit", "minor units")
    assert run("lead", "show", "client")["blocked_by"] == ["api"]
    assert run("lead", "show", "web")["blocked_by"] == ["api"]
    run("dev", "start", "web", error="blocked by api")
    run("dev", "submit", "client", "--note", "Done", "--evidence", "Passed", error="blocked")


def test_roles_and_review_binding(project):
    run("lead", "delegate", "api", *ASSIGN)
    run("lead", "delegate", "api", *ASSIGN, error="already exists")
    run("qa", "start", "api", error="assignee")
    run("dev", *SUBMIT, error="start")
    run("dev", "start", "api")
    run("lead", *SUBMIT, error="assignee")
    run("dev", *SUBMIT, "--memory-key", "missing", error="missing")
    sid = run("dev", *SUBMIT)["submission"]["id"]
    review(sid, "--approve", actor="dev", error="reviewer")
    review(sid, "--approve", actor="lead", error="reviewer")
    review(sid, "--approve", "--request-changes", error="exactly one")
    review(sid, error="exactly one")
    assert len(project.list_keys("tasks/api/")) == 3
    review(sid, "--approve")
    review(sid, "--request-changes", error="awaits review")
    run("dev", *SUBMIT, error="await review")
    assert len(project.list_keys("tasks/api/")) == 4


def test_invalid_delegation_has_no_side_effects(project):
    run("lead", "delegate", "api", *ASSIGN, "--depends-on", "other", error="unknown")
    run("lead", "delegate", "api", *ASSIGN, "--depends-on", "API", error="itself")
    run(
        "lead",
        "delegate",
        "api",
        "--to",
        "qa",
        "--reviewer",
        "QA",
        "--brief",
        "test",
        error="independent",
    )
    run("lead", "delegate", "api", *ASSIGN[:-1], "hf_" + "X" * 31, error="credentials")
    run("lead", "delegate", "a/b", *ASSIGN, error="may not contain")
    assert not project.list_keys("tasks/")


def git(*args):
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
    )


def test_submit_and_approval_check_git_checkout(project, tmp_path, monkeypatch):
    git("init", "-q")
    source = Path("contract")
    source.write_text("dollars")
    git("add", "contract")
    git("commit", "-qm", "Before")
    start()
    source.write_text("cents")
    run("dev", *SUBMIT, error="clean")
    git("commit", "-qam", "After")
    submission = run("dev", *SUBMIT)["submission"]
    sid = submission["id"]
    assert run("qa", "show", "api")["revision_check"] == "matches"
    with monkeypatch.context() as m:
        m.chdir(tmp_path)  # Review outside the Git checkout must also fail.
        assert run("qa", "show", "api")["revision_check"] == "unknown"
        review(sid, "--approve", error="submitted revision")
    source.write_text("edited")
    review(sid, "--approve", error="clean")
    git("commit", "-qam", "Other work")
    assert run("qa", "show", "api")["revision_check"] == "changed"
    review(sid, "--approve", error="submitted revision")
    git("checkout", "-q", "--detach", submission["revision"])
    review(sid, "--approve")


def test_git_failure_blocks_transitions_but_allows_inspection(project, monkeypatch):
    git("init", "-q")
    start()
    run("dev", *SUBMIT, error="inspect Git")  # No commit yet.
    git("commit", "--allow-empty", "-qm", "Initial")
    Path("nested").mkdir()
    monkeypatch.chdir("nested")
    source = Path("changed")
    source.write_text("dirty")
    original = subprocess.run

    def timeout_status(args, **kwargs):
        if "status" in args:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return original(args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", timeout_status)
        run("dev", *SUBMIT, error="inspect Git")
    assert show(project, "api")["status"] == "in_progress"
    source.unlink()
    sid = run("dev", *SUBMIT)["submission"]["id"]
    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", timeout_status)
        assert show(project, "api")["revision_check"] == "unknown"
        review(sid, "--approve", error="inspect Git")
    assert show(project, "api")["status"] == "submitted"
    review(sid, "--approve")


def test_git_review_cannot_approve_unpinned_submission(project):
    start()
    sid = run("dev", *SUBMIT)["submission"]["id"]
    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "Initial")
    review(sid, "--approve", error="revision")
    review(sid, "--request-changes")


@pytest.mark.parametrize("backend", ["s3", "hf"])
def test_competing_review_cannot_erase_history(project, monkeypatch, backend):
    # Simulate a second reviewer invocation using a pre-update listing. The same
    # in-memory S3 fixture exercises both key layouts, with no real HF calls.
    start()
    sid = run("dev", *SUBMIT)["submission"]["id"]
    cfg = {"backend": backend, "agent_id": "qa"}
    if backend == "hf":
        monkeypatch.setattr(project, "bucket_privacy", lambda: True, raising=False)
    previous = project.list_keys("tasks/api/")
    advance(project, cfg, "api", "approved", submission=sid, note="accepted")
    with monkeypatch.context() as patch:
        patch.setattr(project, "list_keys", lambda prefix: previous)
        if backend == "s3":
            with pytest.raises(click.ClickException, match="competing update"):
                advance(project, cfg, "api", "changes_requested", submission=sid, note="rejected")
        else:
            advance(project, cfg, "api", "changes_requested", submission=sid, note="rejected")
    if backend == "s3":
        assert show(project, "api")["review"]["note"] == "accepted"
    else:
        assert len(project.list_keys("tasks/api/")) == 5
        with pytest.raises(click.ClickException, match="Competing"):
            show(project, "api")


def test_interrupted_or_rewritten_history_is_rejected(project):
    start()
    key = "tasks/api/00000001.json"
    project.put_json(key, {**project.get_json(key), "brief": "replaced"})
    run("qa", "show", "api", error="diverged")
    project.delete(key)
    run("qa", "show", "api", error="missing task events")


@pytest.mark.parametrize("privacy", [False, None])
def test_hf_checks_privacy_before_delegation_and_again_before_start(project, monkeypatch, privacy):
    cfg = {"backend": "hf", "agent_id": "lead"}
    private = privacy
    monkeypatch.setattr(project, "bucket_privacy", lambda: private, raising=False)
    assignment = {"assignee": "dev", "reviewer": "qa", "brief": "Verify units", "depends_on": []}
    with pytest.raises(click.ClickException, match="verified private"):
        advance(project, cfg, "api", "assigned", **assignment)
    assert project.list_keys("tasks/") == []

    private = True
    advance(project, cfg, "api", "assigned", **assignment)
    private = privacy
    with pytest.raises(click.ClickException, match="verified private"):
        advance(project, {**cfg, "agent_id": "dev"}, "api", "in_progress")
    assert show(project, "api")["status"] == "assigned"
    assert len(project.list_keys("tasks/")) == 1
