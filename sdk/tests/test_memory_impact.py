"""An impact query checks explicit dependencies without claiming or changing anything."""

import json
import os

import click
import pytest
from click.testing import CliRunner

from tracecraft.cli.memory import memory
from tracecraft.config import save_config
from tracecraft.records import finish, memory_path, remember
from tracecraft.store import get_store
from tracecraft.tasks import advance, impact

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Uses local object storage")
KEY = "api.units"


@pytest.fixture
def project(tmp_path):
    save_config(dict(backend="local", bucket=str(tmp_path), project="shop", agent_id="lead"))
    store, _ = get_store()
    remember(store, "lead", KEY, "dollars", source="api.md")
    finish(
        store,
        "wire",
        "dev",
        state="complete",
        note="not part of report",
        next_agent="qa",
        next_action="check",
        memory_keys=[KEY],
    )
    return store


def approve(store, task, deps=(), *, pin=False):
    dev = {"agent_id": "dev"}
    advance(
        store, dev, task, "assigned", depends_on=deps, assignee="dev", reviewer="qa", brief="Test"
    )
    advance(store, dev, task, "in_progress")
    row = advance(
        store,
        dev,
        task,
        "submitted",
        note="Done",
        evidence="Pass",
        memory_keys=[KEY] if pin else [],
    )
    advance(
        store,
        {"agent_id": "qa"},
        task,
        "approved",
        submission=row["submission"]["id"],
        note="Checked",
    )


def test_impact_diamond_and_correction(project):
    approve(project, "api", pin=True)
    approve(project, "web", ["api"])
    approve(project, "mobile", ["api"])
    approve(project, "release", ["web", "mobile"])
    approve(project, "unrelated")
    report = impact(project, KEY)
    assert report["source"] == "api.md" and report["value"] == "dollars"
    assert not any(t["needs_review"] for t in report["tasks"])
    assert report["handoffs"] == [dict(step="wire", status="complete", pin="unchanged")]

    remember(project, "lead", KEY, "cents", source="thread:pricing")
    approve(project, "client", pin=True)
    project.put_json("messages/lead/unread.json", {"message": "ignore"})
    before = project.list_keys(detail=True)
    result = CliRunner().invoke(memory, ["impact", KEY, "--json"])
    assert result.exit_code == 0 and "not part of report" not in result.output
    report = json.loads(result.output)
    assert report["source"] == "thread:pricing" and report["value"] == "cents"
    assert report["handoffs"][0]["pin"] == "changed"
    tasks = {row["task"]: row for row in report["tasks"]}
    assert len(tasks) == len(report["tasks"]) == 5
    assert tasks["api"]["relation"] == "direct" and tasks["api"]["pin"] == "changed"
    assert tasks["client"]["pin"] == "unchanged" and not tasks["client"]["needs_review"]
    assert tasks["release"]["relation"] == "indirect" and tasks["release"]["needs_review"]
    assert tasks["release"]["via"] == ["web", "mobile"]
    assert tasks["web"]["via"] == ["api"]
    plain = CliRunner().invoke(memory, ["impact", KEY])
    assert "thread:pricing" in plain.output and "via=web,mobile" in plain.output
    assert project.list_keys(detail=True) == before


def test_missing_decision_and_mismatched_handoff(project):
    approve(project, "api", pin=True)
    project.delete(memory_path(KEY))
    report = impact(project, KEY)
    assert report["state"] == report["handoffs"][0]["pin"] == "missing"
    assert report["tasks"][0]["needs_review"]
    project.put_json(memory_path(KEY), {"value": 42})
    project.put_json("steps/wire/status.json", {"agent": "dev", "status": "complete"})
    report = impact(project, KEY)
    assert report["state"] == report["tasks"][0]["pin"] == "invalid"
    assert report["handoffs"] == []
    assert report["warnings"] == [{"step": "wire", "warnings": ["handoff_mismatch"]}]


def test_refuse_racing_correction_and_broken_dependency(project, monkeypatch):
    original = project.list_keys

    def update(prefix):
        if prefix == "steps/":
            remember(project, "lead", KEY, "dollars")
        return original(prefix)

    with monkeypatch.context() as patch:
        patch.setattr(project, "list_keys", update)
        with pytest.raises(click.ClickException, match="changed during"):
            impact(project, KEY)
    approve(project, "api", pin=True)
    approve(project, "web", ["api"])
    for key in project.list_keys("tasks/api/"):
        project.delete(key)
    with pytest.raises(click.ClickException, match="Missing dependency"):
        impact(project, KEY)
