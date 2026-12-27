"""Exercise the Workspace's trusted server boundary with a disposable demo."""

import os

import click
import pytest

from tracecraft.cli.workspace import demo_project, dispatch

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Uses local object storage")


def test_demo_resume_matches_live_records_and_keeps_the_configured_agent(tmp_path, monkeypatch):
    store, cfg = demo_project(tmp_path)
    keys = store.list_keys("")

    def deny(*args, **kwargs):
        pytest.fail("Resume attempted to mutate the project or inspect the host checkout")

    for name in ("delete", "replace_json", "put_json", "put_file"):
        monkeypatch.setattr(store, name, deny)
    monkeypatch.setattr("tracecraft.resume.checkout", deny)
    listing = dispatch(store, cfg, dict(action="resume_list", agent_id="claude"))
    assert listing["agent"] == "alex"
    assert [(item["kind"], item["id"]) for item in listing["items"]] == [
        ("step", "api"),
        ("step", "search"),
        ("task", "client"),
    ]
    query = dict(action="resume", kind="step", agent_id="claude", session=["codex", "secret"])
    with pytest.raises(click.ClickException, match="unavailable"):
        dispatch(store, cfg, dict(query, id="checkout"))
    stale = dispatch(store, cfg, dict(query, id="api", budget=512))
    assert stale["state"] == "verify" and stale["revision_check"] == "matches"
    assert stale["memory"][0]["state"] == "changed_since_handoff"
    assert "integer cents" in stale["brief"] and "decimal dollars" not in stale["brief"]
    assert stale["guidance"] and stale["used"] <= stale["budget"] == 512
    assert "session" not in stale and "next_action" not in stale
    ready = dispatch(store, cfg, dict(query, id="search"))
    assert ready["state"] == "ready" and ready["next_action"] in ready["brief"]
    task = dispatch(store, cfg, dict(query, kind="task", id="client"))
    assert task["state"] == "blocked" and task["blocked_by"] == ["contract"]
    assert keys == store.list_keys("")


@pytest.mark.parametrize(
    "fields",
    [dict(budget=True), dict(budget=65537), dict(id="../api"), dict(id="x\\y"), dict(kind="file")],
)
def test_resume_rejects_invalid_requests(tmp_path, fields):
    store, cfg = demo_project(tmp_path)
    with pytest.raises(click.ClickException):
        dispatch(store, cfg, dict({"action": "resume", "kind": "step", "id": "api"}, **fields))
