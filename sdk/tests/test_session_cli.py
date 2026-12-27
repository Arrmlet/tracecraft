"""End-to-end tests for `tracecraft session` CLI.

Stack:
  - moto's @mock_aws for the S3 backend (in-process, no network)
  - tmp_path for a fake ~/.claude/projects/<encoded-cwd>/ tree
  - monkeypatch on tracecraft.cli.session.STATE_DIR so state files don't pollute $HOME
  - CliRunner to drive the actual CLI

What we prove here:
  1. mirror --once uploads the first part starting from offset 0
  2. mirror --once again on the same session uploads ONLY the new bytes as part-00001
  3. seq numbering survives state-file deletion (derived from bucket LIST)
  4. redaction default-on: a planted AWS key disappears from the bucket part and shows in meta counts
  5. --no-redact passes raw bytes through
  6. session list shows the session after upload
  7. session show <sid> --tail N concatenates parts and prints the right lines
  8. session stop clears local state and marks ended_at in meta
"""

from __future__ import annotations

import json
from pathlib import Path

import boto3
import pytest
from click.testing import CliRunner
from moto import mock_aws

import tracecraft.cli.session as session_mod
from tracecraft.cli import cli
from tracecraft.harness.claude_code import _encode_cwd


BUCKET = "tc-session-test"
PROJECT = "demo"


# ---------- shared fixtures ----------


@pytest.fixture
def s3_env(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket=BUCKET)
        yield


@pytest.fixture
def cli_env(tmp_path, monkeypatch, s3_env):
    """Wires up:
      - state dir under tmp_path (isolated from real $HOME)
      - tracecraft config pointing at moto bucket
      - fake ~/.claude/projects tree at tmp_path/dot-claude
      - a project cwd at tmp_path/proj with a starter JSONL session file
    Returns: (runner, cwd, session_file, session_id)
    """
    # 1. state dir
    state_dir = tmp_path / "mirror-state"
    monkeypatch.setattr(session_mod, "STATE_DIR", state_dir)

    # 2. tracecraft config -> point ~/.tracecraft/config.json at the moto bucket
    fake_home = tmp_path / "fake-home"
    (fake_home / ".tracecraft").mkdir(parents=True)
    cfg = {
        "backend": "s3",
        "endpoint": None,
        "bucket": BUCKET,
        "project": PROJECT,
        "agent_id": "tester",
        "access_key": "testing",
        "secret_key": "testing",
    }
    profile = fake_home / ".tracecraft" / "config.json"
    profile.write_text(json.dumps(cfg))
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("TRACECRAFT_CONFIG", str(profile))

    # 3. fake Claude Code session under cwd
    dot_claude_root = tmp_path / "dot-claude" / "projects"
    cwd = tmp_path / "proj"
    cwd.mkdir()
    pdir = dot_claude_root / _encode_cwd(cwd)
    pdir.mkdir(parents=True)
    session_file = pdir / "sess-abc12345.jsonl"
    session_file.write_bytes(b"")

    # 4. Point ClaudeCodeHarness root at our fake tree.
    # The harness reads Path.home()/".claude"/"projects" by default — easier to
    # monkeypatch the class default by replacing the registry entry with a factory.
    from tracecraft.harness import REGISTRY
    from tracecraft.harness.claude_code import ClaudeCodeHarness

    original = REGISTRY["claude-code"]

    def factory():
        return ClaudeCodeHarness(root=dot_claude_root)

    monkeypatch.setitem(REGISTRY, "claude-code", factory)
    # get_harness instantiates with no args; we routed it through a callable
    # that captures `root` via closure, so the protocol contract is preserved.

    runner = CliRunner()
    yield runner, cwd, session_file, "sess-abc12345"

    # restore (monkeypatch teardown handles env/state_dir; restore registry too)
    REGISTRY["claude-code"] = original


def _bucket_keys():
    """Return all keys under PROJECT/ stripped of the project prefix."""
    client = boto3.client("s3")
    resp = client.list_objects_v2(Bucket=BUCKET, Prefix=f"{PROJECT}/")
    return [obj["Key"][len(PROJECT) + 1 :] for obj in resp.get("Contents", [])]


def _get_meta(session_id):
    client = boto3.client("s3")
    key = f"{PROJECT}/sessions/claude-code/{session_id}/meta.json"
    obj = client.get_object(Bucket=BUCKET, Key=key)
    return json.loads(obj["Body"].read())


# ---------- tests ----------


def test_session_fixture_pins_mock_storage_even_in_configured_checkout(cli_env, monkeypatch):
    _, cwd, _, _ = cli_env
    monkeypatch.chdir(cwd)
    (cwd / ".tracecraft.json").write_text("This local profile must not be read")
    cfg = session_mod.load_config()
    assert (cfg["backend"], cfg["bucket"], cfg["project"]) == ("s3", BUCKET, PROJECT)


def test_mirror_uploads_first_part(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"role":"user","content":"hi"}\n')

    r = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r.exit_code == 0, r.output
    assert "part-00000-" in r.output

    keys = _bucket_keys()
    parts = [k for k in keys if "/part-" in k]
    assert len(parts) == 1
    assert parts[0].startswith(f"sessions/claude-code/{sid}/part-00000-")
    assert f"sessions/claude-code/{sid}/meta.json" in keys


def test_mirror_second_call_uploads_only_new_bytes(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"role":"user","content":"first"}\n')
    r1 = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r1.exit_code == 0, r1.output

    # Append more
    with open(sess, "ab") as f:
        f.write(b'{"role":"assistant","content":"second"}\n')
    r2 = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r2.exit_code == 0, r2.output
    assert "part-00001-" in r2.output

    keys = _bucket_keys()
    parts = sorted(k for k in keys if "/part-" in k)
    assert len(parts) == 2

    # Verify the second part contains only the appended line
    client = boto3.client("s3")
    p1 = client.get_object(Bucket=BUCKET, Key=f"{PROJECT}/{parts[1]}")["Body"].read()
    assert p1 == b'{"role":"assistant","content":"second"}\n'

    meta = _get_meta(sid)
    assert len(meta["parts"]) == 2
    assert meta["total_source_bytes"] == sess.stat().st_size


def test_mirror_skips_when_no_new_bytes(cli_env):
    runner, cwd, sess, _sid = cli_env
    sess.write_bytes(b'{"x":1}\n')
    r1 = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r1.exit_code == 0
    r2 = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r2.exit_code == 0
    assert "nothing new" in r2.output


def test_seq_derived_from_bucket_survives_state_loss(cli_env, tmp_path):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"a":1}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])

    # Nuke local state — simulating user wiped ~/.tracecraft or moved machines
    for p in session_mod.STATE_DIR.iterdir():
        p.unlink()

    with open(sess, "ab") as f:
        f.write(b'{"a":2}\n')
    r = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r.exit_code == 0, r.output
    # Recover the offset from committed metadata. No replay of existing lines.
    assert _get_meta(sid)["parts"][-1]["cursor_range"] == [8, 16]
    assert "part-00001-" in r.output

    keys = sorted(_bucket_keys())
    parts = [k for k in keys if "/part-" in k]
    assert len(parts) == 2
    # Confirm both seqs are present and disjoint
    seqs = sorted(int(k.rsplit("/", 1)[-1].split("-")[1]) for k in parts)
    assert seqs == [0, 1]


def test_redaction_default_on_scrubs_aws_key(cli_env):
    runner, cwd, sess, sid = cli_env
    leak = b'{"tool":"bash","output":"export AWS_KEY=AKIAIOSFODNN7EXAMPLE\\n"}\n'
    sess.write_bytes(leak)

    r = runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert r.exit_code == 0, r.output

    client = boto3.client("s3")
    parts = [k for k in _bucket_keys() if "/part-" in k]
    body = client.get_object(Bucket=BUCKET, Key=f"{PROJECT}/{parts[0]}")["Body"].read()
    assert b"AKIAIOSFODNN7EXAMPLE" not in body
    assert b"[REDACTED:aws_access_key]" in body

    meta = _get_meta(sid)
    assert meta["redaction_counts"].get("aws_access_key") == 1


def test_no_redact_passes_raw_bytes(cli_env):
    runner, cwd, sess, sid = cli_env
    leak = b'{"k":"AKIAIOSFODNN7EXAMPLE"}\n'
    sess.write_bytes(leak)

    r = runner.invoke(
        cli,
        ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd), "--no-redact"],
    )
    assert r.exit_code == 0, r.output

    client = boto3.client("s3")
    parts = [k for k in _bucket_keys() if "/part-" in k]
    body = client.get_object(Bucket=BUCKET, Key=f"{PROJECT}/{parts[0]}")["Body"].read()
    assert b"AKIAIOSFODNN7EXAMPLE" in body
    meta = _get_meta(sid)
    assert meta["redaction_counts"] == {}


def test_session_list_shows_uploaded_session(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"x":1}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])

    r = runner.invoke(cli, ["session", "list"])
    assert r.exit_code == 0, r.output
    assert "claude-code" in r.output
    assert sid[:8] in r.output


def test_session_show_tails_concatenated_parts(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b"line1\n")
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    with open(sess, "ab") as f:
        f.write(b"line2\nline3\n")
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])

    r = runner.invoke(cli, ["session", "show", sid, "--tail", "2"])
    assert r.exit_code == 0, r.output
    assert "--- tail ---" in r.output
    assert "line2" in r.output
    assert "line3" in r.output
    assert "line1" not in r.output.split("--- tail ---")[1]  # not in the tail block


def test_session_stop_clears_state_and_marks_ended(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"x":1}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])

    state_files_before = list(session_mod.STATE_DIR.glob("*.json"))
    assert state_files_before, "expected state file to exist after mirror"

    r = runner.invoke(cli, ["session", "stop", sid])
    assert r.exit_code == 0, r.output
    assert "state_cleared=True" in r.output

    state_files_after = list(session_mod.STATE_DIR.glob("*.json"))
    assert not state_files_after

    meta = _get_meta(sid)
    assert meta.get("ended_at") is not None


def test_follow_all_mirrors_multiple_and_picks_up_new_session(cli_env, monkeypatch):
    """--all follows every session in the folder and picks up one that appears mid-run."""
    runner, cwd, sess, sid = cli_env
    pdir = sess.parent
    # session A already exists
    sess.write_bytes(b'{"sid":"A","t":1}\n')

    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] == 1:
            # after the first cycle, a SECOND claude-code session appears in the folder
            (pdir / "sess-bbb99999.jsonl").write_bytes(b'{"sid":"B","t":1}\n')
        elif calls["n"] >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(session_mod.time, "sleep", fake_sleep)

    r = runner.invoke(
        cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd), "--all"]
    )
    assert r.exit_code == 0, r.output
    assert "following ALL claude-code sessions" in r.output
    # both sessions got announced as followed
    assert "session=sess-abc12345" in r.output
    assert "session=sess-bbb99999" in r.output

    # Both sessions exist as separate folders in the bucket
    keys = _bucket_keys()
    a_parts = [k for k in keys if "sess-abc12345/part-" in k]
    b_parts = [k for k in keys if "sess-bbb99999/part-" in k]
    assert a_parts, "session A should have been mirrored"
    assert b_parts, "session B (appeared mid-run) should have been mirrored"
    # ended_at stamped on both at clean stop
    assert _get_meta("sess-abc12345").get("ended_at") is not None
    assert _get_meta("sess-bbb99999").get("ended_at") is not None


def test_all_rejects_session_id(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"x":1}\n')
    r = runner.invoke(
        cli,
        [
            "session",
            "mirror",
            "--harness",
            "claude-code",
            "--cwd",
            str(cwd),
            "--all",
            "--session-id",
            sid,
        ],
    )
    assert r.exit_code != 0
    assert "drop --session-id" in r.output


def test_compact_merges_parts_byte_identical(cli_env):
    """compact merges N parts into 1, deletes originals, leaves replay unchanged."""
    runner, cwd, sess, sid = cli_env
    # Three separate flushes -> three parts.
    sess.write_bytes(b'{"t":1}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    with open(sess, "ab") as f:
        f.write(b'{"t":2}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    with open(sess, "ab") as f:
        f.write(b'{"t":3}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])

    parts_before = sorted(k for k in _bucket_keys() if "/part-" in k)
    assert len(parts_before) == 3
    # capture the full reassembled tail before compaction
    show_before = runner.invoke(cli, ["session", "show", sid, "--tail", "10"])

    r = runner.invoke(cli, ["session", "compact", sid])
    assert r.exit_code == 0, r.output
    assert "merged 3 parts -> 1" in r.output

    parts_after = sorted(k for k in _bucket_keys() if "/part-" in k)
    assert len(parts_after) == 1, f"expected one merged part, got {parts_after}"

    # Replay is byte-identical: same three lines, same order.
    show_after = runner.invoke(cli, ["session", "show", sid, "--tail", "10"])
    tail_before = show_before.output.split("--- tail ---")[1]
    tail_after = show_after.output.split("--- tail ---")[1]
    assert tail_before == tail_after
    assert '{"t":1}' in tail_after and '{"t":2}' in tail_after and '{"t":3}' in tail_after

    meta = _get_meta(sid)
    assert len(meta["parts"]) == 1
    assert meta["parts"][0]["compacted_from"] == 3


def test_compact_keep_tail_leaves_newest_untouched(cli_env):
    """--keep-tail N leaves the newest N parts so a live --follow isn't disturbed."""
    runner, cwd, sess, sid = cli_env
    for i in range(3):
        with open(sess, "ab") as f:
            f.write(b'{"t":%d}\n' % i)
        runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    assert len([k for k in _bucket_keys() if "/part-" in k]) == 3

    r = runner.invoke(cli, ["session", "compact", sid, "--keep-tail", "1"])
    assert r.exit_code == 0, r.output
    # 2 merged into 1, plus the 1 kept = 2 parts total
    assert len([k for k in _bucket_keys() if "/part-" in k]) == 2
    assert "kept_tail=1" in r.output


def test_compact_noop_when_single_part(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"t":1}\n')
    runner.invoke(cli, ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd)])
    r = runner.invoke(cli, ["session", "compact", sid])
    assert r.exit_code == 0, r.output
    assert "nothing to compact" in r.output
    assert len([k for k in _bucket_keys() if "/part-" in k]) == 1


def test_follow_loops_then_stops_cleanly_on_interrupt(cli_env, monkeypatch):
    """--follow mirrors repeatedly, picking up appends, then Ctrl-C marks ended.

    We replace time.sleep with a fake that lets the loop run a few iterations,
    appending new bytes between them, then raises KeyboardInterrupt to simulate
    Ctrl-C — so no real waiting happens and the clean-stop path is exercised.
    """
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"turn":1}\n')

    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] == 1:
            # between iteration 1 and 2, the agent writes more
            with open(sess, "ab") as f:
                f.write(b'{"turn":2}\n')
        elif calls["n"] >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(session_mod.time, "sleep", fake_sleep)

    r = runner.invoke(
        cli,
        ["session", "mirror", "--harness", "claude-code", "--cwd", str(cwd), "--follow"],
    )
    assert r.exit_code == 0, r.output
    assert "following claude-code" in r.output
    assert "stopping" in r.output
    assert "ended" in r.output

    # Two flushes => two disjoint parts (turn 1, then turn 2)
    parts = sorted(k for k in _bucket_keys() if "/part-" in k)
    assert len(parts) == 2
    client = boto3.client("s3")
    p1 = client.get_object(Bucket=BUCKET, Key=f"{PROJECT}/{parts[1]}")["Body"].read()
    assert p1 == b'{"turn":2}\n'

    # Clean stop stamped ended_at
    meta = _get_meta(sid)
    assert meta.get("ended_at") is not None


def test_follow_rejects_nonpositive_interval(cli_env):
    runner, cwd, sess, _sid = cli_env
    sess.write_bytes(b'{"x":1}\n')
    r = runner.invoke(
        cli,
        [
            "session",
            "mirror",
            "--harness",
            "claude-code",
            "--cwd",
            str(cwd),
            "--follow",
            "--interval",
            "0",
        ],
    )
    assert r.exit_code != 0
    assert "--interval must be > 0" in r.output


def test_mirror_unknown_session_id_errors_cleanly(cli_env):
    runner, cwd, _sess, _sid = cli_env
    r = runner.invoke(
        cli,
        [
            "session",
            "mirror",
            "--harness",
            "claude-code",
            "--cwd",
            str(cwd),
            "--session-id",
            "does-not-exist",
        ],
    )
    assert r.exit_code != 0
    assert "No claude-code session found" in r.output


def test_show_unknown_session_errors_cleanly(cli_env):
    runner, _cwd, _sess, _sid = cli_env
    r = runner.invoke(cli, ["session", "show", "ghost-sid"])
    assert r.exit_code != 0
    assert "session not found" in r.output


@pytest.mark.parametrize("name", ["codex", "hermes", "openclaw"])
@pytest.mark.parametrize("flags", [[], ["--all"], ["--all", "--dry-run"]])
def test_unscoped_discovery_requires_exact_id(cli_env, name, flags, monkeypatch):
    runner, *_ = cli_env
    monkeypatch.setattr(session_mod, "get_store", lambda: pytest.fail("store touched"))
    monkeypatch.setattr(session_mod, "get_harness", lambda _: pytest.fail("discovered sessions"))
    result = runner.invoke(cli, ["session", "mirror", "--harness", name, *flags])
    assert result.exit_code == 1
    assert "--session-id" in result.output


def test_local_ids_and_offline_dry_run(cli_env, monkeypatch):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"content":"do not print"}\n')
    monkeypatch.setattr(session_mod, "get_store", lambda: pytest.fail("store touched"))
    config = Path.home() / ".tracecraft" / "config.json"
    cfg = json.loads(config.read_text())
    cfg["endpoint"] = "https://user:sensitive@storage.test:9000/token?authentication=private"
    config.write_text(json.dumps(cfg))
    local = runner.invoke(cli, ["session", "local", "--cwd", str(cwd)])
    assert local.exit_code == 0 and sid in local.output
    result = runner.invoke(cli, ["session", "mirror", "--all", "--dry-run", "--cwd", str(cwd)])
    assert result.exit_code == 0, result.output
    assert all(
        t in result.output for t in (sid, BUCKET, PROJECT, "storage.test:9000", "redaction=on")
    )
    assert all(
        t not in result.output
        for t in ("do not print", "sensitive", "authentication=private", "/token?")
    )
    assert not session_mod.STATE_DIR.exists()


@pytest.mark.parametrize("target", ["bucket", "project"])
def test_confirm_additional_destination_and_start_at_zero(cli_env, target):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"role":"user","content":"start"}\n')
    cmd = ["session", "mirror", "--cwd", str(cwd), "--session-id", sid]
    first = runner.invoke(cli, cmd)
    assert first.exit_code == 0 and "0 lost" not in first.output
    config = Path.home() / ".tracecraft" / "config.json"
    original = config.read_text()
    cfg = json.loads(original)
    cfg[target] = "another-destination"
    client = boto3.client("s3")
    if target == "bucket":
        client.create_bucket(Bucket=cfg["bucket"])
    config.write_text(json.dumps(cfg))
    with sess.open("ab") as f:
        f.write(b'{"role":"assistant","content":"finish"}\n')
    blocked = runner.invoke(cli, cmd)
    assert blocked.exit_code == 1 and "--allow-new-destination" in blocked.output
    assert not client.list_objects_v2(Bucket=cfg["bucket"], Prefix=f"{cfg['project']}/").get(
        "Contents"
    )
    result = runner.invoke(cli, [*cmd, "--allow-new-destination"])
    assert result.exit_code == 0, result.output
    replay = runner.invoke(cli, ["session", "replay", sid])
    assert (
        replay.exit_code == 0 and replay.output.count("start") == replay.output.count("finish") == 1
    )
    assert len(list(session_mod.STATE_DIR.glob("*.json"))) == 2

    # Returning to the first destination keeps its own committed offset.
    config.write_text(original)
    assert runner.invoke(cli, cmd).exit_code == 0
    meta = _get_meta(sid)
    assert len(meta["parts"]) == 2 and meta["total_source_bytes"] == sess.stat().st_size


def test_state_destination_identity_has_no_credentials(tmp_path):
    cfg = {"backend": "s3", "bucket": BUCKET, "project": PROJECT, "endpoint": "https://example.org"}

    def path(harness="codex", sid="abc", **kwargs):
        return session_mod.state_path(tmp_path, {**cfg, **kwargs}, harness, sid)

    assert (
        len(
            {
                path(),
                path(backend="hf"),
                path("hermes"),
                path(sid="def"),
                path(endpoint="https://test"),
            }
        )
        == 5
    )
    assert path(secret_key="another-secret") == path()
    assert "secret" not in str(path(endpoint="https://secret@host").name)


def test_legacy_state_requires_confirmation_for_empty_target(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"content":"intro"}\n')
    session_mod.STATE_DIR.mkdir()
    legacy = session_mod.STATE_DIR / f"{sid}.json"
    old = {"harness": "claude-code", "session_id": sid, "cursor": sess.stat().st_size}
    legacy.write_text(json.dumps(old))
    cmd = ["session", "mirror", "--cwd", str(cwd), "--session-id", sid]
    result = runner.invoke(cli, cmd)
    assert result.exit_code == 1 and "unscoped cursor" in result.output
    assert _bucket_keys() == []
    assert runner.invoke(cli, [*cmd, "--allow-new-destination"]).exit_code == 0
    assert _get_meta(sid)["parts"][0]["cursor_range"][0] == 0
    assert json.loads(legacy.read_text()) == old
    # Simulate upgrading an existing v0.2.5 bucket with obsolete unscoped state.
    for p in session_mod.STATE_DIR.glob("*.*.json"):
        p.unlink()
    legacy.write_text(json.dumps({**old, "cursor": 0}))
    with sess.open("ab") as f:
        f.write(b'{"content":"next"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    assert _get_meta(sid)["parts"][1]["cursor_range"][0] == old["cursor"]


def test_session_list_and_harness_collision(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"content":"first project"}\n')
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    assert runner.invoke(cli, cmd).exit_code == 0
    dated = Path.home() / ".codex" / "sessions" / "2026" / "06" / "30"
    dated.mkdir(parents=True)
    other = dated / f"rollout-2026-06-30T12-00-00-{sid}.jsonl"
    other.write_bytes(b'{"content":"second project"}\n')
    (dated / "rollout-2026-06-30T12-00-01-unrelated.jsonl").write_bytes(b'{"content":"wrong"}\n')
    result = runner.invoke(cli, ["session", "mirror", "--harness", "codex", "--session-id", sid])
    assert result.exit_code == 0, result.output
    assert len(list(session_mod.STATE_DIR.glob("*.json"))) == 2
    assert not any("unrelated" in key for key in _bucket_keys())
    assert runner.invoke(cli, ["session", "list"]).output.count(sid) == 2
    for command in ["show", "stop", "replay", "compact"]:
        ambiguous = runner.invoke(cli, ["session", command, sid])
        assert ambiguous.exit_code == 1 and "--harness" in ambiguous.output
    replay = runner.invoke(cli, ["session", "replay", sid, "--harness", "codex"])
    assert replay.exit_code == 0 and "second project" in replay.output
    assert "first project" not in replay.output
    assert runner.invoke(cli, ["session", "stop", sid, "--harness", "codex"]).exit_code == 0
    assert len(list(session_mod.STATE_DIR.glob("*.json"))) == 1


def test_partial_record_is_held_for_redaction(cli_env):
    runner, cwd, sess, sid = cli_env
    sess.write_bytes(b'{"key":"AKIAIOSFOD')
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    result = runner.invoke(cli, cmd)
    assert result.exit_code == 0 and "unfinished" in result.output
    assert _bucket_keys() == []
    with sess.open("ab") as f:
        f.write(b'NN7EXAMPLE"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    assert _get_meta(sid)["redaction_counts"] == {"aws_access_key": 1}
    sess.write_bytes(b"")
    result = runner.invoke(cli, cmd)
    assert result.exit_code == 1 and "shrank" in result.output


@pytest.mark.parametrize("compacted", [False, True])
def test_legacy_partial_cursor_never_uploads_a_secret_suffix(cli_env, compacted):
    runner, cwd, sess, sid = cli_env
    # v0.2.5 could commit part of a line. Its compacted manifests omitted cursor_range.
    partial = b'{"key":"AKIAIOSFOD'
    sess.write_bytes(partial)
    size = len(partial)
    part = {"seq": 0, "uuid": "1234abcd", "uploaded_bytes": size}
    if compacted:
        part["compacted_from"] = 2
    else:
        part["cursor_range"] = [0, size]
    meta = {
        "session_id": sid,
        "harness": "claude-code",
        "source_path": str(sess),
        "total_source_bytes": size,
        "total_uploaded_bytes": size,
        "parts": [part],
    }
    prefix = f"{PROJECT}/sessions/claude-code/{sid}/"
    client = boto3.client("s3")
    client.put_object(Bucket=BUCKET, Key=prefix + "part-00000-1234abcd.jsonl", Body=partial)
    client.put_object(Bucket=BUCKET, Key=prefix + "meta.json", Body=json.dumps(meta))
    before = _bucket_keys()
    for suffix in (b"", b'NN7EXAMPLE"}\n'):
        sess.write_bytes(partial + suffix)
        result = runner.invoke(cli, ["session", "mirror", "--cwd", str(cwd)])
        assert result.exit_code == 1 and "partial JSONL record" in result.output
        assert "AKIA" not in result.output and "EXAMPLE" not in result.output
        assert _bucket_keys() == before and _get_meta(sid) == meta
        assert not list(session_mod.STATE_DIR.glob("*.json"))


@pytest.mark.parametrize("action", ["stop", "interrupt", "compact"])
def test_manifest_updates_preserve_overlapping_uploads(cli_env, monkeypatch, action):
    """Attempt a real flush just before the CLI publishes its updated manifest."""
    fcntl = pytest.importorskip("fcntl")
    runner, cwd, sess, sid = cli_env
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    for i in (1, 2):
        with sess.open("a") as stream:
            stream.write(json.dumps({"content": f"entry-{i}"}) + "\n")
        assert runner.invoke(cli, cmd).exit_code == 0

    store, cfg = session_mod.get_store()
    monkeypatch.setattr(session_mod, "get_store", lambda: (store, cfg))
    harness = session_mod.get_harness("claude-code")
    session = harness.active_session(cwd)

    def flush():
        return session_mod.mirror_once(
            store, cfg, harness, "claude-code", session, state_dir=session_mod.STATE_DIR
        )

    # Avoid blocking the test on a contended lock. Retry a deferred writer after release.
    flock = fcntl.flock
    monkeypatch.setattr(fcntl, "flock", lambda fd, op: flock(fd, op | fcntl.LOCK_NB))
    put = store.put_json
    deferred = False

    def publish(key, meta):
        nonlocal deferred
        monkeypatch.setattr(store, "put_json", put)
        with sess.open("a") as stream:
            stream.write('{"content":"entry-3"}\n')
        try:
            assert flush()
        except BlockingIOError:
            deferred = True
        put(key, meta)

    def interrupt(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(store, "put_json", publish)
    if action == "interrupt":
        monkeypatch.setattr(session_mod.time, "sleep", interrupt)
        args = [*cmd, "--follow"]
    else:
        args = ["session", action, sid]
    result = runner.invoke(cli, args)
    assert result.exit_code == 0, (result.output, result.exception)
    if deferred:
        assert flush()
    replay = runner.invoke(cli, ["session", "replay", sid])
    assert replay.exit_code == 0 and "uncommitted" not in replay.output
    assert all(replay.output.count(f"entry-{i}") == 1 for i in (1, 2, 3))


def test_missing_committed_part_blocks_replay_append_and_compaction(cli_env):
    runner, cwd, sess, sid = cli_env
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    sess.write_bytes(b'{"content":"hello"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    key = next(k for k in _bucket_keys() if "/part-" in k)
    boto3.client("s3").delete_object(Bucket=BUCKET, Key=f"{PROJECT}/{key}")
    with sess.open("ab") as f:
        f.write(b'{"content":"again"}\n')
    for args in (
        ["session", "show", sid],
        ["session", "replay", sid],
        ["session", "compact", sid],
        cmd,
    ):
        result = runner.invoke(cli, args)
        assert result.exit_code == 1 and "missing part" in result.output
    assert len(_get_meta(sid)["parts"]) == 1


def test_interrupted_metadata_update_does_not_duplicate_replay(cli_env, monkeypatch):
    from tracecraft.s3 import S3

    runner, cwd, sess, sid = cli_env
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    sess.write_bytes(b'{"content":"hello"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    with sess.open("ab") as f:
        f.write(b'{"content":"again"}\n')

    def interrupt(*args, **kwargs):
        raise RuntimeError("interrupted before metadata")

    with monkeypatch.context() as edit:
        edit.setattr(S3, "put_json", interrupt)
        assert runner.invoke(cli, cmd).exit_code != 0
    assert len([k for k in _bucket_keys() if "/part-" in k]) == 2
    assert runner.invoke(cli, cmd).exit_code == 0
    replay = runner.invoke(cli, ["session", "replay", sid])
    assert "uncommitted" in replay.output
    assert replay.output.count("hello") == replay.output.count("again") == 1


def test_local_replay_handles_harnesses_and_hides_tool_details(tmp_path, monkeypatch):
    monkeypatch.setattr(session_mod, "get_store", lambda: pytest.fail("store touched"))
    path = tmp_path / "synthetic.jsonl"
    rows = [
        {
            "timestamp": "09:14",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Claude text"},
                    {"type": "tool_use", "name": "Read", "input": {"path": "private_file"}},
                ],
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "Codex text"}],
            },
        },
        {
            "type": "message",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "OpenClaw text"}],
            },
        },
        {
            "role": "assistant",
            "content": "Hermes text\x1b[C",
            "timestamp": 1234,
            "tool_calls": "sensitive",
        },
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows) + "{\n")
    args = ["session", "replay", "--file", str(path)]
    run = CliRunner()
    result = run.invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert all(
        t in result.output
        for t in (
            "09:14",
            "Claude text",
            "Read",
            "Codex text",
            "OpenClaw text",
            "Hermes text",
            "invalid JSON",
        )
    )
    assert all(t not in result.output for t in ("private_file", "sensitive", "\x1b"))
    result = run.invoke(cli, [*args, "--tail", "2", "--tools"])
    assert result.exit_code == 0 and "sensitive" in result.output and "Claude" not in result.output


def test_ambiguous_encoded_project_fails_closed(cli_env):
    runner, cwd, sess, _ = cli_env
    alternate = cwd.parent / "project.other"
    sess.write_text(json.dumps({"cwd": str(alternate), "content": "wrong project"}) + "\n")
    run = runner.invoke(cli, ["session", "mirror", "--cwd", str(cwd)])
    assert run.exit_code == 1 and "another project" in run.output
    assert not _bucket_keys()


def test_follow_skips_unchanged_remote_reads(cli_env, monkeypatch):
    runner, cwd, sess, _ = cli_env
    sess.write_bytes(b'{"content":"first"}\n')
    from unittest.mock import Mock

    mirror = Mock(wraps=session_mod.mirror_once)
    monkeypatch.setattr(session_mod, "mirror_once", mirror)

    # Three polls, with one unchanged cycle between two appends.
    def pause(_):
        pause.cycles += 1
        if pause.cycles == 2:
            with sess.open("ab") as stream:
                stream.write(b'{"content":"second"}\n')
        if pause.cycles == 3:
            raise KeyboardInterrupt

    pause.cycles = 0
    monkeypatch.setattr(session_mod.time, "sleep", pause)
    run = runner.invoke(cli, ["session", "mirror", "--cwd", str(cwd), "--all"])
    assert run.exit_code == 0 and mirror.call_count == 2
    assert "2 part(s) uploaded this run" in run.output


def test_duplicate_local_rollout_id_rejected(cli_env):
    runner, *_ = cli_env
    day = Path.home() / ".codex" / "sessions" / "2026" / "01" / "01"
    day.mkdir(parents=True)
    for n in range(2):
        (day / f"rollout-2026-01-01T12-00-0{n}-same.jsonl").write_text("{}\n")
    result = runner.invoke(cli, ["session", "mirror", "--harness", "codex", "--session-id", "same"])
    assert result.exit_code == 1 and "Multiple local files" in result.output
    assert not _bucket_keys()


def test_restart_after_stop_and_compact_preserves_position(cli_env):
    runner, cwd, sess, sid = cli_env
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    for i in range(3):
        with sess.open("a") as stream:
            stream.write(json.dumps({"content": f"entry-{i}"}) + "\n")
        assert runner.invoke(cli, cmd).exit_code == 0
    assert runner.invoke(cli, ["session", "compact", sid, "--keep-tail", "1"]).exit_code == 0
    assert runner.invoke(cli, ["session", "compact", sid]).exit_code == 0
    assert runner.invoke(cli, ["session", "stop", sid]).exit_code == 0
    with sess.open("a") as stream:
        stream.write('{"content":"entry-3"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    replay = runner.invoke(cli, ["session", "replay", sid])
    assert replay.exit_code == 0 and replay.output.count("entry-") == 4
    assert _get_meta(sid)["ended_at"] is None


def test_hermes_mirror_preserves_rowid_and_resumes_after_compaction(cli_env, tmp_path, monkeypatch):
    import sqlite3

    runner, *_ = cli_env
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    db = sqlite3.connect(tmp_path / "state.db")
    try:
        db.executescript("""
            CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at REAL);
            CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT);
            INSERT INTO sessions VALUES ('first',0),('other',1);
            INSERT INTO messages VALUES (1,'first','user','first entry');
            INSERT INTO messages VALUES (2,'other','user','private');
            """)
        cmd = [
            "session",
            "mirror",
            "--harness",
            "hermes",
            "--session-id",
            "first",
            "--min-bytes",
            "10",
        ]
        first = runner.invoke(cli, cmd)
        assert first.exit_code == 0 and "uploaded part" in first.output
        for n in (4, 9):
            db.execute(
                "INSERT INTO messages VALUES (?, 'first', 'assistant', ?)", (n, f"entry-{n}")
            )
            db.commit()
            assert runner.invoke(cli, cmd).exit_code == 0
            if n == 4:
                assert runner.invoke(cli, ["session", "compact", "first"]).exit_code == 0
        replay = runner.invoke(cli, ["session", "replay", "first"])
        assert replay.exit_code == 0
        assert all(replay.output.count(text) == 1 for text in ("first entry", "entry-4", "entry-9"))
        assert "private" not in replay.output
    finally:
        db.close()


def test_append_with_mismatched_project_never_uploads(cli_env):
    runner, cwd, session, sid = cli_env
    session.write_text(json.dumps({"sessionId": sid, "cwd": str(cwd)}) + "\n")
    args = ["session", "mirror", "--cwd", str(cwd), "--session-id", sid]
    assert runner.invoke(cli, args).exit_code == 0
    before = _bucket_keys()
    with session.open("a") as f:
        f.write(json.dumps({"sessionId": sid, "cwd": str(cwd.parent / "different-project")}) + "\n")
    res = runner.invoke(cli, args)
    assert res.exit_code == 1 and "another project" in res.output
    assert _bucket_keys() == before


@pytest.mark.parametrize("keep_checkpoint", [True, False])
def test_replaced_rollout_does_not_splice_a_different_session(cli_env, keep_checkpoint):
    runner, *_ = cli_env
    path = Path.home() / ".codex/sessions/2026/12/12/rollout-2026-12-12T01-01-01-chat.jsonl"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"role":"user","content":"first"}\n')
    cmd = ["session", "mirror", "--harness", "codex", "--session-id", "chat"]
    assert runner.invoke(cli, cmd).exit_code == 0
    before = _bucket_keys()
    if not keep_checkpoint:
        next(session_mod.STATE_DIR.glob("*.json")).unlink()
    path.rename(path.with_suffix(".old"))
    path.write_bytes(b'{"role":"user","content":"other"}\n{"role":"user","content":"recent"}\n')
    result = runner.invoke(cli, cmd)
    assert result.exit_code == 1 and "source changed" in result.output
    assert _bucket_keys() == before
    replay = runner.invoke(cli, ["session", "replay", "chat"])
    assert replay.exit_code == 0 and "first" in replay.output and "recent" not in replay.output


def test_resume_rejects_same_encoded_directory_even_without_new_cwd(cli_env):
    runner, cwd, _, sid = cli_env
    project, other = cwd / "work.A", cwd / "work-A"
    assert _encode_cwd(project) == _encode_cwd(other)
    source = cwd.parent / "dot-claude" / "projects" / _encode_cwd(project) / f"{sid}.jsonl"
    source.parent.mkdir()
    source.write_text(json.dumps({"cwd": str(project), "content": "first"}) + "\n")
    cmd = ["session", "mirror", "--session-id", sid, "--cwd"]
    assert runner.invoke(cli, [*cmd, str(project)]).exit_code == 0
    before = _get_meta(sid)
    with source.open("a") as stream:
        stream.write('{"content":"no directory hint"}\n')
    result = runner.invoke(cli, [*cmd, str(other)])
    assert result.exit_code == 1 and "another project" in result.output
    assert _get_meta(sid) == before


def test_checkpoint_recovery_normalizes_mixed_redaction_then_appends_locally(cli_env, monkeypatch):
    runner, cwd, source, sid = cli_env
    cmd = ["session", "mirror", "--cwd", str(cwd)]
    token = "AKIAIOSFODNN7EXAMPLE"
    for args in ([], ["--no-redact"]):
        with source.open("a") as stream:
            stream.write(json.dumps({"content": token}) + "\n")
        assert runner.invoke(cli, [*cmd, *args]).exit_code == 0
    assert runner.invoke(cli, ["session", "compact", sid]).exit_code == 0
    state = next(session_mod.STATE_DIR.glob("*.json"))
    assert token not in state.read_text() and "source_check" not in _get_meta(sid)
    state.write_text("{}")  # old checkpoint, no continuity check
    with source.open("a") as stream:
        stream.write('{"content":"after recovery"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    assert json.loads(state.read_text())["source_check"]
    # Normal appends should not need historical part downloads.
    from tracecraft.s3 import S3

    monkeypatch.setattr(S3, "get_file", lambda *_: pytest.fail("Unexpected old part download"))
    with source.open("a") as stream:
        stream.write('{"content":"normal append"}\n')
    assert runner.invoke(cli, cmd).exit_code == 0
    assert _get_meta(sid)["total_source_bytes"] == source.stat().st_size


def test_hermes_follow_retries_empty_read_at_same_row_id(cli_env, monkeypatch):
    import sqlite3

    from tracecraft.harness.hermes import HermesHarness

    runner, *_ = cli_env
    path = Path.home() / ".hermes/state.db"
    path.parent.mkdir()
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at REAL);
        CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT);
        INSERT INTO sessions VALUES ('one',0);
        INSERT INTO messages VALUES (1,'one','user','retried');
    """)
    db.close()
    original = HermesHarness.read_new
    attempts = []
    sleeps = iter([None, None])

    def read(self, sess, cursor):
        attempts.append(cursor)
        if len(attempts) == 1:
            return b"", cursor
        return original(self, sess, cursor)

    def wait(_):
        if next(sleeps, False) is False:
            raise KeyboardInterrupt

    monkeypatch.setattr(HermesHarness, "read_new", read)
    monkeypatch.setattr(session_mod.time, "sleep", wait)
    cmd = ["session", "mirror", "--harness", "hermes", "--session-id", "one"]
    result = runner.invoke(cli, [*cmd, "--follow"])
    assert result.exit_code == 0 and attempts == [0, 0]
    replay = runner.invoke(cli, ["session", "replay", "one"])
    assert replay.exit_code == 0 and replay.output.count("retried") == 1
