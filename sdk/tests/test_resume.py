"""Resume uses only the selected evidence and never advances another workflow."""

import json
import os
import subprocess
from pathlib import Path

import click
import pytest

from tracecraft.local import Local
from tracecraft.mirror import session_prefix, upload_part
from tracecraft.records import acquire, checkout, finish, memory_path, remember
from tracecraft.resume import inspect_work, list_work
from tracecraft.tasks import advance

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Uses local object storage")
KEY = "api.units"
ACTION = "Check client formatting 🧪"
SECRET = "unrelated-private-content"


def commit():
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "--no-gpg-sign",
            "--allow-empty",
            "-qm",
            "fixture",
        ],
        check=True,
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(var, raising=False)
    subprocess.run(["git", "init", "-q"], check=True)
    commit()
    cfg = dict(backend="local", bucket=str(tmp_path), project="shop", agent_id="qa")
    store = Local(cfg["bucket"], cfg["project"])
    remember(store, "dev", KEY, "dollars", source="api.md")
    return store, cfg


def handoff(store, name="api", **kwargs):
    data = dict(
        state="complete",
        note="Delivered",
        next_agent="qa",
        next_action=ACTION,
        memory_keys=[KEY],
    )
    if "revision" not in kwargs:
        data["revision"] = checkout(Path.cwd())
    finish(store, name, "dev", **{**data, **kwargs})


def expect(result, state):
    assert result["state"] == state
    assert len(result["brief"].encode()) == result["used"] <= result["budget"]
    assert SECRET not in json.dumps(result)
    if state != "ready":
        assert not result.get("next_action")
        if state != "done":
            assert result["reasons"]
        assert ACTION not in result["brief"]


@pytest.mark.parametrize(
    "change", ["decision", "deleted", "dirty", "moved", "unpinned", "dirty-pin"]
)
def test_stale_evidence_suppresses_action(project, change):
    store, cfg = project
    pin = {} if change == "unpinned" else checkout(Path.cwd())
    if change == "dirty-pin":
        pin["dirty"] = True
    handoff(store, revision=pin)
    if change == "decision":
        remember(store, "dev", KEY, "cents")
    elif change == "deleted":
        store.delete(memory_path(KEY))
    elif change == "dirty":
        Path("untracked").touch()
    elif change == "moved":
        commit()
    expect(inspect_work(store, cfg, kind="step", id="api"), "verify")


@pytest.mark.parametrize("change", ["old", "missing", "wrong-owner", "wrong-recipient", "no-id"])
def test_interrupted_or_conflicting_handoff(project, change):
    store, cfg = project
    handoff(store)
    key = "steps/api/handoff.json"
    if change == "missing":
        store.delete(key)
    elif change == "no-id":
        for path in (key, "steps/api/status.json"):
            doc = store.get_json(path)
            del doc["handoff_id"]
            store.put_json(path, doc)
    elif change == "wrong-owner":
        store.put_json("steps/api/claim.json", {"agent": "other"})
    else:
        doc = store.get_json(key)
        doc["handoff_id" if change == "old" else "next_agent"] = "other"
        store.put_json(key, doc)
    expect(inspect_work(store, cfg, kind="step", id="api"), "verify")


@pytest.mark.parametrize(
    "fields,state",
    [
        ({"state": "blocked"}, "blocked"),
        ({"state": "needs_review"}, "verify"),
        ({"next_action": " "}, "verify"),
    ],
)
def test_only_actionable_completed_steps_are_ready(project, fields, state):
    store, cfg = project
    handoff(store, **fields)
    expect(inspect_work(store, cfg, kind="step", id="api"), state)


def test_long_untrusted_action_is_neither_executed_nor_partially_recommended(project):
    store, cfg = project
    action = "touch should-not-run # " + "🧪" * 150
    handoff(store, next_action=action)
    result = inspect_work(store, cfg, kind="step", id="api", budget=384)
    expect(result, "ready")
    assert result["budget"] == 384
    assert result["next_action"] == action
    assert "touch" not in result["brief"]
    assert not Path("should-not-run").exists()


def test_only_explicit_successor_matters_even_if_claim_write_was_interrupted(project):
    store, cfg = project
    handoff(store, memory_keys=[])
    acquire(store, "client", "other")
    store.delete("steps/client/status.json")
    for successor in (None, "unclaimed"):
        result = inspect_work(store, cfg, kind="step", id="api", next_step=successor)
        expect(result, "ready")
        assert ACTION in result["brief"]
    expect(inspect_work(store, cfg, kind="step", id="api", next_step="client"), "owned")


@pytest.mark.parametrize("record", ["claim", "status", "handoff"])
def test_null_successor_record_does_not_mean_unclaimed(project, record):
    store, cfg = project
    handoff(store)
    key = f"steps/client/{record}.json"
    store.put_json(key, None)
    result = inspect_work(store, cfg, kind="step", id="api", next_step="client")
    expect(result, "verify")
    assert "successor_unverified" in result["reasons"]
    assert result["successor"]["status"] == "unknown"
    assert store.exists(key)


@pytest.mark.parametrize("field", ["value", "source", "key"])
def test_nonready_brief_suppresses_action_repeated_in_linked_memory(project, field):
    store, cfg = project
    key = ACTION if field == "key" else KEY
    value = ACTION if field == "value" else "Use cents"
    source = ACTION if field == "source" else "contract.md"
    remember(store, "dev", key, value, source=source)
    remember(store, "dev", "locale", "Use USD")
    handoff(store, memory_keys=[key, "locale"])
    current = inspect_work(store, cfg, kind="step", id="api")
    expect(current, "ready")
    assert ACTION in current["brief"]
    commit()
    stale = inspect_work(store, cfg, kind="step", id="api")
    expect(stale, "verify")
    assert stale["memory"] == current["memory"]
    assert "Use USD" in stale["brief"]
    if field != "key":
        assert KEY in stale["brief"]
        assert ("contract.md" if field == "value" else "Use cents") in stale["brief"]


def test_owned_brief_suppresses_embedded_duplicate_but_keeps_owner(project):
    store, cfg = project
    remember(store, "dev", KEY, f"Original proposal: {ACTION} before release.")
    handoff(store)
    acquire(store, "client", "other")
    result = inspect_work(store, cfg, kind="step", id="api", next_step="client")
    expect(result, "owned")
    assert "other" in result["brief"]
    assert KEY in result["brief"]


@pytest.mark.parametrize("fault", [None, "missing", "truncated", "cursor"])
def test_read_only_manifest_check_never_reads_transcripts_or_mail(project, monkeypatch, fault):
    store, cfg = project
    handoff(store)
    remember(store, "dev", "elsewhere", SECRET)
    prefix = session_prefix("codex", "example")
    body = json.dumps({"text": SECRET}).encode() + b"\n"
    part = upload_part(store, prefix, 0, body)
    part["cursor_range"] = [0, len(body)]
    meta = dict(harness="codex", session_id="example", parts=[part], total_uploaded_bytes=len(body))
    if fault == "cursor":
        meta["total_source_bytes"] = len(body) + 1
    store.put_json(prefix + "meta.json", meta)
    key = prefix + f"part-00000-{part['uuid']}.jsonl"
    if fault == "missing":
        store.delete(key)
    elif fault == "truncated":
        store.put_json(key, {})

    def deny(*args, **kwargs):
        pytest.fail("Unexpected mutation or file download")

    for name in ("put_json", "replace_json", "put_file", "get_file", "delete"):
        monkeypatch.setattr(store, name, deny)
    get_json, list_keys = store.get_json, store.list_keys

    def read(key, **kwargs):
        assert key.startswith("steps/api/") or key in {memory_path(KEY), prefix + "meta.json"}
        return get_json(key, **kwargs)

    def listing(prefix="", *args, **kwargs):
        assert prefix.startswith(("steps/", "tasks/", session_prefix("codex", "example")))
        return list_keys(prefix, *args, **kwargs)

    monkeypatch.setattr(store, "get_json", read)
    monkeypatch.setattr(store, "list_keys", listing)
    assert SECRET not in json.dumps(list_work(store, cfg))
    result = inspect_work(store, cfg, kind="step", id="api", session=("codex", "example"))
    expect(result, "verify" if fault else "ready")
    assert result["session"]["manifest_ok"] is (fault is None)
    assert [entry["key"] for entry in result["memory"]] == [KEY]


def assign(store, name, worker="dev", reviewer="qa", deps=(), brief="Test"):
    advance(
        store,
        {"agent_id": "lead"},
        name,
        "assigned",
        depends_on=deps,
        assignee=worker,
        reviewer=reviewer,
        brief=brief,
    )


def submit(store, name="api", deps=(), pins=(KEY,)):
    dev = {"agent_id": "dev"}
    assign(store, name, deps=deps)
    advance(store, dev, name, "in_progress")
    row = advance(store, dev, name, "submitted", note="Done", evidence="Passed", memory_keys=pins)
    return row["submission"]["id"]


@pytest.mark.parametrize("change", ["decision", "revision"])
def test_reviewer_must_recheck_drifted_submission(project, change):
    store, cfg = project
    submit(store)
    result = inspect_work(store, cfg, kind="task", id="api")
    expect(result, "ready")
    assert result["next_agent"] == "qa"
    assert result["evidence"] == "Passed"
    if change == "decision":
        remember(store, "dev", KEY, "cents")
    else:
        commit()
    expect(inspect_work(store, cfg, kind="task", id="api"), "verify")


def test_approved_transitive_dependency_can_become_stale(project):
    store, cfg = project
    for name, deps, pins in (("api", (), [KEY]), ("web", ["api"], [])):
        submission = submit(store, name, deps, pins)
        advance(store, cfg, name, "approved", submission=submission, note="Checked")
        expect(inspect_work(store, cfg, kind="task", id=name), "done")
    assign(store, "publish", "qa", "lead", ["web"])
    expect(inspect_work(store, cfg, kind="task", id="publish"), "ready")
    remember(store, "dev", KEY, "cents")
    result = inspect_work(store, cfg, kind="task", id="publish")
    expect(result, "blocked")
    assert result["blocked_by"] == ["api"]


def test_changes_requested_routes_the_fix_back_to_the_worker(project):
    store, cfg = project
    dev = {**cfg, "agent_id": "dev"}
    submission = submit(store)
    with pytest.raises(click.ClickException):
        inspect_work(store, dev, kind="task", id="api")
    advance(store, cfg, "api", "changes_requested", submission=submission, note="Test rounding")
    with pytest.raises(click.ClickException):
        inspect_work(store, cfg, kind="task", id="api")
    result = inspect_work(store, dev, kind="task", id="api")
    expect(result, "ready")
    assert result["owner"] == result["next_agent"] == "dev"
    assert result["review"] == "Test rounding"


def test_oversized_handoff_cannot_hide_an_assignment(project):
    store, cfg = project
    handoff(store, next_agent="other", note=SECRET * 4000)
    assign(store, "web", "qa", "lead")
    result = list_work(store, cfg)
    assert result["truncated"]
    assert [item["id"] for item in result["items"]] == ["web"]
    assert SECRET not in json.dumps(result)
    with pytest.raises(click.ClickException, match="oversized"):
        inspect_work(store, cfg, kind="step", id="api")


@pytest.mark.parametrize("identity", [None, "", " ", 1, "bad\nname"])
def test_invalid_profile_never_broadens_access(project, identity):
    store, cfg = project
    handoff(store)
    cfg["agent_id"] = identity
    with pytest.raises(click.ClickException, match="recipient"):
        list_work(store, cfg)
    for kind in ("step", "task"):
        with pytest.raises(click.ClickException, match="recipient"):
            inspect_work(store, cfg, kind=kind, id="api")


def test_out_of_scope_or_unknown_work_is_not_inspectable(project):
    store, cfg = project
    handoff(store, next_agent="lead", note=SECRET, next_action=SECRET)
    assign(store, "api", reviewer="lead", brief=SECRET)
    assert list_work(store, cfg)["items"] == []
    for kind in ("step", "task"):
        for name in ("api", "absent"):
            with pytest.raises(click.ClickException) as exc:
                inspect_work(store, cfg, kind=kind, id=name)
            assert SECRET not in str(exc.value)


@pytest.mark.parametrize("count", [24, 101])
def test_sparse_pages_do_not_silently_drop_directed_work(project, count):
    store, cfg = project
    revision = checkout(Path.cwd())
    for i in range(count):
        handoff(store, f"early-{i}", next_agent="lead", note=SECRET, revision=revision)
    handoff(store, "z")
    assign(store, "z", "qa", "lead")
    report = list_work(store, cfg)
    assert report["agent"] == "qa"
    assert SECRET not in json.dumps(report)
    seen = {(item["kind"], item["id"]) for item in report["items"]}
    expected = {("step", "z"), ("task", "z")}
    assert seen <= expected
    assert seen == expected or (count > 100 and report["truncated"] is True)
