"""Integration checks with synthetic evidence and an isolated project."""

import json

import boto3
import click
import pytest
from click.testing import CliRunner
from moto import mock_aws

from tracecraft.cli import cli
from tracecraft.extract import extract
from tracecraft.knowledge import consolidate, publish
from tracecraft.recall import recall
from tracecraft.records import memory_path
from tracecraft.store import get_store


@pytest.fixture
def project(tmp_path, monkeypatch):
    cfg = dict(
        backend="s3",
        project="test",
        agent_id="lead",
        bucket="review-example",
        endpoint=None,
        access_key="testing",
        secret_key="testing",
    )
    profile = tmp_path / "mock.json"
    profile.write_text(json.dumps(cfg))
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=cfg["bucket"])
        yield get_store()[0]


def run(*args, ok=True):
    result = CliRunner().invoke(cli, ["memory", *args])
    assert result.exit_code == (0 if ok else 1), (result.output, result.exception)
    return result.output


def test_preview_without_config_then_private_only(tmp_path, monkeypatch):
    path = tmp_path / "input.md"
    path.write_text("Decision [price.unit]: Use cents in src/basket.py.\nOther message omitted.")
    rows = json.loads(run("capture", str(path), "--json"))
    assert rows["mode"] == "preview" and len(rows["items"]) == 1
    fake = type("NoPublish", (), {"bucket_privacy": lambda self: None})()
    monkeypatch.setattr("tracecraft.cli.knowledge.get_store", lambda: (fake, {"backend": "hf"}))
    assert "private" in run("capture", str(path), "--publish", ok=False)
    assert (
        extract(
            "Decision: Use token "
            + chr(96)
            + "demo-432"
            + chr(96)
            + ".\nDecision: Shared passphrase is demo"
        )
        == []
    )


def test_correction_survives_late_capture_and_stale_writer(project, tmp_path):
    file = tmp_path / "notes.md"
    file.write_text("Decision [price.unit]: Store dollars for src/basket.py.")
    args = ("capture", str(file), "--publish", "--json")
    assert json.loads(run(*args))["stored"] == 1
    query = ("recall", "price unit", "--file", "src/basket.py", "--json")
    assert "Candidate decision" in json.loads(run(*query))["context"]
    run("set", "price.unit", "dollars")
    ver = json.loads(run("get", "price.unit", "--with-meta"))["version"]
    assert "Replacing" in run(
        "set", "price.unit", "cents", "--source", "basket.md", "--if-version", ver
    )
    before = project.get_json(memory_path("price.unit"))
    assert "version" in run("set", "price.unit", "dollars", "--if-version", ver, ok=False)
    assert json.loads(run(*args))["duplicates"] == 1
    file.write_text("Decision [price.unit]: Set amounts in mills for src/basket.py.")
    assert json.loads(run(*args))["stored"] == 1
    assert len(json.loads(run("candidates", "price.unit"))) == 2
    assert before == project.get_json(memory_path("price.unit"))
    result = json.loads(run(*query))
    assert "cents" in result["context"] and "mills" not in result["context"]
    assert result["warnings"] == [{"key": "price.unit", "reason": "overruled_by_live"}]
    assert len(json.loads(run("history", "price.unit", "--json"))) == 2
    project.delete(memory_path("price.unit"))
    missing = json.loads(run(*query))
    assert not missing["items"] and missing["warnings"][0]["reason"] == "missing_live_record"


def test_conflicting_evidence_withheld_not_merged_by_text(project):
    publish(project, extract("Failure [a.key]: Use floats for src/price.py."))
    assert "Candidate failure" in run("recall", "floats")
    publish(project, extract("Decision [a.key]: Use floats for src/price.py."))
    result = json.loads(run("recall", "floats", "--json"))
    assert not result["items"] and result["warnings"][0]["reason"] == "conflicting_candidates"
    run("set", "a.key", "Use integer cents")
    assert "integer cents" in run("recall", "integer")


def test_malformed_candidate_never_influences_result(project):
    publish(project, extract("Decision [a.key]: Use cents."))
    (path,) = project.list_keys("observations/")
    project.put_json(path, dict(project.get_json(path), value="forged"))
    with pytest.raises(click.ClickException, match="content"):
        consolidate(project)


def test_full_batch_and_bounded_scans():
    class Store:
        def __init__(self):
            self.data = {}

        def put_json(self, key, doc, if_none_match=False):
            self.data[key] = doc

        def get_json(self, key, **kwargs):
            return self.data.get(key)

        def list_keys(self, prefix):
            return [k for k in self.data if k.startswith(prefix)]

    store = Store()
    publish(
        store,
        extract("\n".join(f"Finding [key{i}]: Validating input pair {i}." for i in range(256))),
    )
    assert len(consolidate(store)[0]) == 256
    publish(store, extract("Constraint [new]: Limit imported rows."))
    with pytest.raises(click.ClickException, match="Narrow"):
        consolidate(store)
    assert len(consolidate(store, keys=["new"])[0]) == 1


def test_files_unknown_and_whole_records_with_terminal_controls():
    records = [
        {"key": "cart.billing", "value": "超" * 30 + " \u202e\u009b", "source": "src/cart.py:3"},
        {"key": "email.queue", "value": "Back off.", "source": "src/email.py"},
    ]
    result = recall(records, "", files=["src/cart.py"])
    assert len(result["items"]) == 1
    assert "\u202e" not in result["context"] and "\u009b" not in result["context"]
    assert result["used"] == len(result["context"].encode())
    assert not recall(records, "", files=["src/unrelated.py"])["items"]
    assert not recall(records, "cart", budget=result["used"] - 1)["context"]
    tight = recall(records, "cart email", budget=67)
    assert tight["skipped_for_budget"] == 1 and "Back off" in tight["context"]
    assert recall(records, "cart", budget=1, count_tokens=lambda s: int(bool(s)))["items"]
