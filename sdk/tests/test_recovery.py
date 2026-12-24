"""End-to-end protocol checks with local, synthetic clients."""

import json
import subprocess

import boto3
import pytest
from click.testing import CliRunner
from moto import mock_aws

from tracecraft.cli import cli
from tracecraft.config import load_config
from tracecraft.records import checkout
from tracecraft.store import get_store


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRACECRAFT_AGENT", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    cfg = {
        "backend": "s3",
        "endpoint": None,
        "bucket": "demo-bucket",
        "agent_id": "writer",
        "project": "shop",
        "access_key": "testing",
        "secret_key": "testing",
    }
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(cfg))
    profile.chmod(0o600)
    (work / ".tracecraft.json").write_text("{}")
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=cfg["bucket"])
        yield get_store()[0]


def run(*args, code=0):
    res = CliRunner().invoke(cli, args)
    assert res.exit_code == code, (res.output, res.exception)
    return res.output


def test_cross_client_resume_is_read_only(project, monkeypatch):
    run("claim", "API")
    run("memory", "set", "api.units", "dollars", "--source", "contract.json")
    run(
        "complete",
        "API",
        "--to",
        "reviewer",
        "--memory-key",
        "api.units",
        "--note",
        "Shipped",
        "--next-action",
        "Verify the client",
    )
    run("send", "reviewer", "Unread")
    monkeypatch.setenv("TRACECRAFT_AGENT", "reviewer")
    assert load_config()["agent_id"] == "reviewer"

    def no_write(*a, **kw):
        pytest.fail("read path attempted a mutation")

    with monkeypatch.context() as m:
        m.setattr(type(project), "put_json", no_write)
        m.setattr(type(project), "delete", no_write)
        for command in ("context", "handoff list"):
            listing = json.loads(run(*command.split(), "--to", "reviewer", "--json"))
            assert listing["steps"][0]["handoff"]["next_action"] == "Verify the client"
            assert not json.loads(run(*command.split(), "--to", "other", "--json"))["steps"]
        result = json.loads(run("context", "--step", "api", "--json"))
        assert result == json.loads(run("handoff", "show", "API", "--json"))
        assert result["owner"] == "writer"
        assert result["memory"][0]["source"] == "contract.json"
        assert result["memory"][0]["state"] == "unchanged"
        assert "Verify the client" in run("handoff", "show", "api")
    assert "Unread" in run("inbox", "--new")
    run("memory", "set", "api.units", "cents", "--source", "v2")
    data = json.loads(run("handoff", "show", "api", "--json"))
    assert data["memory"][0]["state"] == "changed_since_handoff"
    assert data["memory"][0]["value"] == "cents"
    project.delete("memory/api/units.json")
    assert "api.units:missing" in run("handoff", "show", "api")


def test_interrupted_memory_write(project, monkeypatch):
    run("memory", "set", "api.units", "cents")
    orig = type(project).put_json

    def interrupt(self, key, doc, *args, **kwargs):
        if key == "memory/api/units.json":
            raise RuntimeError("interrupted")
        return orig(self, key, doc, *args, **kwargs)

    monkeypatch.setattr(type(project), "put_json", interrupt)
    run("memory", "set", "api.units", "dollars", code=1)
    history = json.loads(run("memory", "history", "api.units", "--json"))
    assert [(e["value"], e["live"]) for e in history] == [("cents", True), ("dollars", False)]
    assert run("memory", "get", "api.units").strip() == "cents"


def test_legacy_and_partial_handoffs(project):
    project.put_json("steps/api/claim.json", {"agent": "writer"})
    partial = json.loads(run("context", "--step", "api", "--json"))
    assert partial["status"] == "in_progress" and partial["owner"] == "writer"
    project.put_json("steps/api/status.json", {"status": "complete", "agent": "writer"})
    assert "missing_handoff" in run("handoff", "list")
    doc = {
        "from_step": "api",
        "from_agent": "writer",
        "note": "legacy note",
        "state": "complete",
        "schema": 2,
    }
    project.put_json("steps/api/handoff.json", doc)
    r = json.loads(run("handoff", "show", "api", "--json"))
    assert r["handoff"] == doc and r["revision_check"] == "unknown"
    project.put_json(
        "steps/api/status.json", {"status": "complete", "agent": "writer", "handoff_id": "new"}
    )
    r = json.loads(run("handoff", "show", "api", "--json"))
    assert "handoff_mismatch" in r["warnings"] and r["handoff"] is None
    project.put_json("steps/api/handoff.json", {"schema": 3})
    assert "invalid_handoff" in run("handoff", "show", "api")
    assert "step_not_found" in run("context", "--step", "unseen", "--json", code=1)


def test_missing_memory_does_not_complete_step(project):
    run("claim", "api")
    run("complete", "api", "--memory-key", "api.units", code=1)
    assert "in_progress" in run("step-status", "api")
    assert not project.exists("steps/api/handoff.json")


def test_prefix_boundaries_and_pagination(project):
    for key in ("api", "api.units", "apiv2.units"):
        run("memory", "set", key, "value")
    assert set(run("memory", "list", "api").splitlines()) == {"api", "api.units"}
    for key in ("_history", "a/b", "a..b", "a."):
        run("memory", "get", key, code=1)
    for sid in ("a", "a-v2", "aa", "z"):
        run("complete", sid, "--note", sid)
    first = json.loads(run("context", "--limit", "1", "--json"))
    assert first["next_after"] == "a"
    nxt = json.loads(run("context", "--after", first["next_after"], "--json"))
    assert [r["step"] for r in nxt["steps"]] == ["a-v2", "aa", "z"]
    assert nxt["next_after"] is None


def test_revision_check(project, tmp_path, monkeypatch):
    cwd = tmp_path / "repo"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.email=example@example.com", "-c", "user.name=Synthetic", *args],
            check=True,
        )

    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "first")
    run("complete", "api", "--next-action", "Check")

    def check():
        return json.loads(run("handoff", "show", "api", "--json"))["revision_check"]

    assert check() == "matches"
    (cwd / "change").touch()
    assert check() == "dirty"
    git("add", "change")
    git("commit", "-qm", "second")
    assert check() == "changed"
    assert checkout(None) == {}


def test_demo_is_offline_and_credentials_free(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACECRAFT_CONFIG", "relative-invalid")
    monkeypatch.chdir(tmp_path)
    result = json.loads(run("demo", "--json"))
    claim = result["claim"]
    assert claim["winners"] == [claim["stored_owner"]]
    assert result["context"]["revision_check"] == "changed"
    assert result["evidence"]["units"] == "cents"
    assert not list(tmp_path.iterdir())
    assert "absolute" in run("context", code=1)


def test_interruption_visible_to_intended_recipient(project, monkeypatch):
    run("complete", "api", "--to", "old", "--note", "Superseded action")
    orig = type(project).put_json

    def interrupt(self, key, doc, *args, **kwargs):
        if key == "steps/api/handoff.json":
            raise RuntimeError("interrupted")
        return orig(self, key, doc, *args, **kwargs)

    monkeypatch.setattr(type(project), "put_json", interrupt)
    run("complete", "api", "--to", "new", "--note", "Updated", code=1)
    result = json.loads(run("handoff", "list", "--to", "new", "--json"))
    assert result["steps"][0]["warnings"] == ["handoff_mismatch"]
    assert "Superseded" not in str(result)
    assert not json.loads(run("handoff", "list", "--to", "old", "--json"))["steps"]


def test_inconsistent_pending_never_releases_a_claim(project):
    project.put_json("steps/api/claim.json", {"agent": "owner"})
    project.put_json("steps/api/status.json", {"status": "pending", "agent": "writer"})
    data = json.loads(run("context", "--step", "api", "--json"))
    assert (data["status"], data["owner"]) == ("in_progress", "owner")
    assert "claim_conflicts_with_pending" in data["warnings"]
