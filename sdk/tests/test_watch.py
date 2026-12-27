"""Local cross-agent notification tests. No network or provider logins."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import boto3
import click
import pytest
from click.testing import CliRunner
from moto import mock_aws

from tracecraft import live, tasks, watch
from tracecraft.cli import cli
from tracecraft.local import Local
from tracecraft.records import remember
from tracecraft.store import store_from_config

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Private watcher journal requires POSIX")
MODEL = "claude-opus-5-5"
ADVICE = "Check an empty file."


@pytest.fixture
def project(tmp_path, monkeypatch):
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(key, raising=False)
    subprocess.run(["git", "init", "--template=", "-q"], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "--no-gpg-sign",
            "--allow-empty",
            "-qm",
            "fixture",
        ],
        check=True,
    )
    cfg = dict(
        backend="local", project="sample", bucket=str(tmp_path / "data"), agent_id="reviewer"
    )
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(cfg))
    profile.chmod(0o600)
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))
    store = Local(cfg["bucket"], cfg["project"])
    remember(store, "dev", "contract", "bytes")
    tasks.advance(
        store,
        cfg,
        "work",
        "assigned",
        assignee="dev",
        reviewer="reviewer",
        brief="Count bytes",
        depends_on=[],
    )
    return store, cfg


def submit(store):
    dev = dict(agent_id="dev")
    if tasks.show(store, "work")["status"] == "assigned":
        tasks.advance(store, dev, "work", "in_progress")
    return tasks.advance(
        store,
        dev,
        "work",
        "submitted",
        note="Done",
        evidence="12 tests passed",
        memory_keys=["contract"],
    )["submission"]["id"]


def run(store, cfg, **kw):
    opts = dict(
        task="work", once=True, timeout=0, interval=0.2, provider=None, model=None, share=False
    )
    seen = []
    watch.run(store, cfg, **{**opts, **kw}, emit=seen.append)
    return seen[0]


def advice(*args):
    return dict(
        body=ADVICE,
        model=MODEL,
        usage={"input_tokens": 30, "output_tokens": 10, "reported_usd": 0.03},
    )


def test_routes_events_and_deduplicates_without_shared_writes(project):
    store, cfg = project
    dev = dict(cfg, agent_id="dev")
    assert run(store, cfg)["event"] == "timeout"
    assert run(store, dev, task=None)["status"] == "assigned"
    assert run(store, dev)["event"] == "timeout"
    first = submit(store)
    before = store.list_keys("")
    event = run(store, cfg)
    assert event["status"] == "submitted" and event["submission"] == first
    assert event["head"] == first and event["trigger"] == "startup"
    assert run(store, cfg, task=None)["event"] == "timeout"
    assert store.list_keys("") == before
    tasks.advance(store, cfg, "work", "changes_requested", submission=first, note="More cases")
    assert run(store, dev)["status"] == "changes_requested"
    second = submit(store)
    assert first != second and run(store, cfg)["submission"] == second
    tasks.advance(store, cfg, "work", "approved", submission=second, note="Checked")
    assert run(store, dev)["status"] == "approved"
    assert run(store, cfg)["event"] == "timeout"


def test_s3_reconnect_with_rotated_credentials_uses_same_local_journal(project, monkeypatch):
    source, cfg = project
    submission = submit(source)
    remote = dict(
        cfg,
        backend="s3",
        bucket="watch-fixture",
        endpoint=None,
        access_key="testing",
        secret_key="testing",
    )
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=remote["bucket"])
        store = store_from_config(remote)
        for key in source.list_keys(""):
            store.put_json(key, source.get_json(key))
        assert run(store, remote)["submission"] == submission
        rotated = dict(remote, secret_key="rotated")
        assert run(store_from_config(rotated), rotated)["event"] == "timeout"
        assert store.list_keys("") == source.list_keys("")
        assert run(source, cfg)["submission"] == submission


def test_unchanged_task_listing_avoids_replaying_history(project, monkeypatch):
    store, cfg = project
    requests = []
    get = store.get_json

    def counted(key, **kwargs):
        requests.append(key)
        return get(key, **kwargs)

    monkeypatch.setattr(store, "get_json", counted)
    tick = iter([0, 0.1, 0.2, 0.3])
    monkeypatch.setattr(watch.time, "monotonic", lambda: next(tick))
    monkeypatch.setattr(watch, "_wait", lambda *_: "interval")
    assert run(store, cfg, timeout=0.26) == {"event": "timeout", "scans": 3}
    assert len(requests) == 1


def test_notify_and_review_are_separate_and_race_safe(project, monkeypatch):
    store, cfg = project
    submission = submit(store)
    calls = []

    def respond(provider, row, model):
        calls.append((provider, row["head"], model))
        return advice()

    monkeypatch.setattr(live, "review_submission", respond)
    assert run(store, cfg)["outcome"] == "notified"
    barrier = Barrier(4)

    def compete(_):
        barrier.wait(5)
        return run(store, cfg, provider="claude", submission=submission, model=MODEL, share=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        events = list(pool.map(compete, range(4)))
    assert sorted(e["outcome"] for e in events) == ["already_reserved"] * 3 + ["complete"]
    assert calls == [("claude", submission, MODEL)]
    assert run(store, cfg, provider="codex", submission=submission)["outcome"] == "already_reserved"
    assert len(calls) == 1
    assert tasks.show(store, "work")["status"] == "submitted"
    keys = store.list_keys("messages/dev/")
    assert len(keys) == 1
    mail = store.get_json(keys[0])
    assert mail["step"] == "work" and ADVICE in mail["message"] and submission in mail["message"]
    stats = watch.review_usage(cfg)
    assert stats["count"] == stats["completed"] == 1
    assert stats["totals"] == advice()["usage"]
    assert stats["samples"]["reported_usd"] == 1
    assert ADVICE not in json.dumps(stats) and "Count bytes" not in json.dumps(stats)
    assert watch.review_usage(dict(cfg, agent_id="dev"))["count"] == 0


def test_waiting_developer_receives_only_current_direct_advisory(project, monkeypatch):
    store, cfg = project
    dev = dict(cfg, agent_id="dev")
    submission = submit(store)
    monkeypatch.setattr(live, "review_submission", advice)

    def arrive(*args):
        assert run(store, cfg, provider="claude", submission=submission, share=True)["sent"]
        return "interval"

    monkeypatch.setattr(watch, "_wait", arrive)
    notice = run(store, dev, timeout=5)
    assert notice["event"] == "advisory" and notice["submission"] == submission
    assert ADVICE not in json.dumps(notice)
    assert not store.exists("messages/dev/_cursor.json")
    assert run(store, dev)["event"] == "timeout"
    tasks.advance(store, cfg, "work", "changes_requested", submission=submission, note="Add tests")
    assert run(store, dev)["status"] == "changes_requested"
    second = submit(store)
    assert submission != second
    assert run(store, dev)["event"] == "timeout"
    key = store.list_keys("messages/dev/")[0]
    store.put_json(key, dict(store.get_json(key), advisory_for=second, **{"from": "other"}))
    assert run(store, dev)["event"] == "timeout"
    assert run(store, cfg, provider="claude", submission=second, share=True)["sent"]
    assert run(store, dev, task=None)["submission"] == second


@pytest.mark.parametrize("drift", ["dirty", "decision", "private-hf"])
def test_drift_blocks_review_before_reserving(project, monkeypatch, drift):
    store, cfg = project
    submission = submit(store)
    if drift == "dirty":
        Path("untracked").touch()
    elif drift == "decision":
        remember(store, "dev", "contract", "characters")
    else:
        cfg["backend"] = "hf"
        monkeypatch.setattr(store, "bucket_privacy", lambda: False, raising=False)
    monkeypatch.setattr(live, "review_submission", lambda *a: pytest.fail("Provider launched"))
    with pytest.raises(click.ClickException):
        run(store, cfg, provider="claude", submission=submission)
    assert watch.review_usage(cfg)["count"] == 0


def test_recheck_after_provider_withholds_stale_advice(project, monkeypatch):
    store, cfg = project
    sub = submit(store)

    def race(*_):
        tasks.advance(store, cfg, "work", "changes_requested", submission=sub, note="Late evidence")
        return advice()

    monkeypatch.setattr(live, "review_submission", race)
    with pytest.raises(click.ClickException, match="withheld"):
        run(store, cfg, provider="claude", submission=sub, share=True)
    assert not store.list_keys("messages/")
    stats = watch.review_usage(cfg)
    assert stats["runs"][0]["outcome"] == "failed"
    assert stats["totals"]["input_tokens"] == 30


@pytest.mark.parametrize("error", [live.ProviderError("Unavailable"), KeyboardInterrupt()])
def test_incomplete_attempt_cannot_repeat_after_restart(project, monkeypatch, error):
    store, cfg = project
    submission = submit(store)

    def fail(*args):
        raise error

    monkeypatch.setattr(live, "review_submission", fail)
    with pytest.raises(type(error)):
        run(store, cfg, provider="claude", submission=submission)
    monkeypatch.setattr(live, "review_submission", lambda *a: pytest.fail("Duplicate launch"))
    assert (
        run(store, cfg, provider="claude", submission=submission)["outcome"] == "already_reserved"
    )
    assert watch.review_usage(cfg)["completed"] == 0
    assert not store.list_keys("messages/")


def test_read_only_default_and_advisory_cli(project, monkeypatch):
    store, cfg = project
    submission = submit(store)
    runner = CliRunner()
    monkeypatch.setattr(live, "review_submission", advice)
    common = ["watch", "--once", "--task", "work", "--json", "--timeout", "0"]
    event = json.loads(runner.invoke(cli, common).output)
    assert event["outcome"] == "notified" and "advice" not in event
    assert watch.review_usage(cfg)["count"] == 0
    result = runner.invoke(
        cli, [*common, "--review-with", "claude", "--submission", submission, "--model", MODEL]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["advice"] == ADVICE
    assert not store.list_keys("messages/")
    assert json.loads(runner.invoke(cli, ["team", "usage", "--json"]).output)["completed"] == 1


def test_review_requires_the_exact_inspected_submission(project, monkeypatch):
    store, cfg = project
    first = submit(store)
    inspected = tasks.show(store, "work")["submission"]
    monkeypatch.setattr(watch, "_wait", lambda *_: pytest.fail("Waited for future submission"))
    monkeypatch.setattr(watch, "_reserve", lambda *_: pytest.fail("Reserved without consent"))
    monkeypatch.setattr(live, "review_submission", lambda *_: pytest.fail("Provider launched"))
    runner = CliRunner()
    command = ["watch", "--task", "work", "--review-with", "codex"]
    for extra in ([], ["--submission", first[:12]]):
        result = runner.invoke(cli, [*command, *extra])
        assert result.exit_code and "--submission" in result.output
    with pytest.raises(click.ClickException, match="submission"):
        run(store, cfg, provider="codex")
    tasks.advance(store, cfg, "work", "changes_requested", submission=first, note="More evidence")
    pinned = [*command, "--submission", first]
    result = runner.invoke(cli, pinned)
    assert result.exit_code and "withheld" in result.output
    updated = tasks.advance(
        store,
        dict(agent_id="dev"),
        "work",
        "submitted",
        note="Done",
        evidence="New private evidence",
    )["submission"]
    assert updated["revision"] == inspected["revision"] and updated["id"] != first
    result = runner.invoke(cli, pinned)
    assert result.exit_code and "withheld" in result.output
    assert watch.review_usage(cfg)["count"] == 0


def test_resubmission_during_reservation_blocks_launch(project, monkeypatch):
    store, cfg = project
    first = submit(store)
    reserve = watch._reserve

    def race(*args):
        assert reserve(*args)
        tasks.advance(store, cfg, "work", "changes_requested", submission=first, note="Add tests")
        assert submit(store) != first
        return True

    monkeypatch.setattr(watch, "_reserve", race)
    monkeypatch.setattr(live, "review_submission", lambda *_: pytest.fail("Provider launched"))
    with pytest.raises(click.ClickException, match="withheld"):
        run(store, cfg, provider="claude", submission=first, share=True)
    assert watch.review_usage(cfg)["count"] == 0
    assert not store.list_keys("messages/")


@pytest.mark.parametrize(
    "args",
    [
        ["--interval", "nan"],
        ["--timeout", "inf"],
        ["--model", "opus"],
        ["--send-to-assignee"],
        ["--submission", "0" * 64],
        ["--review-with", "claude"],
        ["--review-with", "claude", "--task", "work", "--model=--plugin-dir"],
        ["--review-with", "claude", "--task", "work", "--model", "bad\nname"],
    ],
)
def test_invalid_arguments_cannot_launch(project, monkeypatch, args):
    submission = submit(project[0])
    monkeypatch.setattr(live, "review_submission", lambda *a: pytest.fail("Unexpected launch"))
    if "--review-with" in args:
        args = [*args, "--submission", submission]
    result = CliRunner().invoke(cli, ["watch", "--timeout", "0", *args])
    assert result.exit_code != 0


@pytest.mark.parametrize("change", ["override", "permissions", "implicit"])
def test_live_needs_explicit_private_profile_and_own_identity(project, monkeypatch, change):
    monkeypatch.setattr(
        "tracecraft.cli.watch.store_from_config", lambda cfg: pytest.fail("Unexpected connection")
    )
    submission = submit(project[0])
    profile = Path(os.environ["TRACECRAFT_CONFIG"])
    if change == "override":
        monkeypatch.setenv("TRACECRAFT_AGENT", "another")
    elif change == "permissions":
        profile.chmod(0o644)
    else:
        monkeypatch.delenv("TRACECRAFT_CONFIG")
        Path(".tracecraft.json").write_bytes(profile.read_bytes())
    monkeypatch.setattr(live, "review_submission", lambda *a: pytest.fail("Unexpected launch"))
    result = CliRunner().invoke(
        cli,
        [
            "watch",
            "--timeout",
            "0",
            "--task",
            "work",
            "--review-with",
            "claude",
            "--submission",
            submission,
        ],
    )
    assert result.exit_code != 0 and "profile" in result.output


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_live_command_restricted_and_reports_only_known_usage(project, monkeypatch, provider):
    store, cfg = project
    submission = submit(store)
    monkeypatch.setattr(live, "_executable", lambda p: "/fake/bin/" + p)
    monkeypatch.setattr(live, "_auth", lambda *a: None)
    monkeypatch.setenv("HF_TOKEN", "secret")

    def stub(command, directory, env, payload, *_):
        assert "HF_TOKEN" not in env and "TRACECRAFT_CONFIG" not in env
        sent = json.loads(payload.splitlines()[-1])
        assert set(sent) == {"brief", "task", "revision", "note", "evidence"}
        assert sent["task"] == "work"
        assert directory != Path.cwd()
        if provider == "claude":
            assert command[command.index("--tools") + 1] == ""
            assert command[command.index("--model") + 1] == MODEL
            assert command[command.index("--max-turns") + 1] == "1"
            return (
                0,
                json.dumps(
                    dict(
                        subtype="success",
                        result=ADVICE,
                        total_cost_usd=0.01,
                        usage={"input_tokens": 1, "output_tokens": 3, "private": "hidden"},
                        modelUsage={MODEL: {}},
                    )
                ).encode(),
                b"",
            )
        assert "--json" in command and "--ephemeral" in command and command[-1] == "-"
        (directory / "answer").write_text(ADVICE)
        return 0, b'{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":3}}', b""

    monkeypatch.setattr(live, "_run", stub)
    result = run(
        store,
        cfg,
        provider=provider,
        submission=submission,
        model=MODEL if provider == "claude" else None,
    )
    assert result["usage"]["input_tokens"] == 1 and result["usage"]["output_tokens"] == 3
    assert ("reported_usd" in result["usage"]) == (provider == "claude")
    assert "hidden" not in json.dumps(result)


def test_equivalent_profile_spellings_cannot_launch_twice(project, monkeypatch):
    store, cfg = project
    submission = submit(store)
    monkeypatch.setattr(live, "review_submission", advice)
    assert run(store, cfg, provider="claude", submission=submission)["outcome"] == "complete"
    alias = dict(cfg, bucket=cfg["bucket"] + "/", endpoint="unused")
    assert (
        run(store, alias, provider="codex", submission=submission)["outcome"] == "already_reserved"
    )
    assert watch.review_usage(alias)["count"] == 1


def test_missing_cli_before_launch_allows_corrected_retry(project, monkeypatch):
    store, cfg = project
    submission = submit(store)
    monkeypatch.setattr(live.shutil, "which", lambda *_: None)
    with pytest.raises(live.PreflightError):
        run(store, cfg, provider="claude", submission=submission)
    assert watch.review_usage(cfg)["count"] == 0
    monkeypatch.setattr(live, "review_submission", advice)
    assert run(store, cfg, provider="claude", submission=submission)["outcome"] == "complete"


def test_advisory_cannot_broadcast_through_a_reserved_identity(project, monkeypatch):
    store, cfg = project
    tasks.advance(
        store,
        cfg,
        "unsafe",
        "assigned",
        assignee="_broadcast",
        reviewer="reviewer",
        brief="Test",
        depends_on=[],
    )
    fake = dict(agent_id="_broadcast")
    tasks.advance(store, fake, "unsafe", "in_progress")
    row = tasks.advance(store, fake, "unsafe", "submitted", note="Done", evidence="Passed")
    monkeypatch.setattr(live, "review_submission", lambda *_: pytest.fail("Provider launched"))
    with pytest.raises(click.ClickException, match="Reserved"):
        run(
            store,
            cfg,
            task="unsafe",
            provider="claude",
            submission=row["submission"]["id"],
            share=True,
        )
    assert not store.list_keys("messages/")
    assert watch.review_usage(cfg)["count"] == 0


def test_assignment_is_delivered_when_prerequisite_clears(project, monkeypatch):
    store, cfg = project
    sub = submit(store)
    tasks.advance(
        store,
        cfg,
        "client",
        "assigned",
        assignee="dev",
        reviewer="reviewer",
        brief="Update client",
        depends_on=["work"],
    )

    def wake(*_):
        tasks.advance(store, cfg, "work", "approved", submission=sub, note="Reviewed")
        return "filesystem"

    monkeypatch.setattr(watch, "_wait", wake)
    result = run(store, dict(cfg, agent_id="dev"), task="client", timeout=3)
    assert (result["trigger"], result["scans"], result["status"]) == ("filesystem", 2, "assigned")


def test_sigterm_unwinds_the_provider_and_restores_handlers(project, monkeypatch):
    import signal

    store, cfg = project
    submission = submit(store)

    def stop(*_):
        signal.raise_signal(signal.SIGTERM)
        pytest.fail("Expected cancellation")

    monkeypatch.setattr(live, "review_submission", stop)

    def unexpected(*_):
        pytest.fail("Expected temporary cancellation handler")

    original = signal.signal(signal.SIGTERM, unexpected)
    try:
        res = CliRunner().invoke(
            cli,
            [
                "watch",
                "--task",
                "work",
                "--review-with",
                "claude",
                "--submission",
                submission,
                "--timeout",
                "0",
            ],
        )
        assert res.exit_code and signal.getsignal(signal.SIGTERM) is unexpected
        assert watch.review_usage(cfg)["runs"][0]["outcome"] == "interrupted"
    finally:
        signal.signal(signal.SIGTERM, original)
