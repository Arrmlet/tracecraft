"""Local team setup uses the same profiles, role gates and task log as the CLI."""

import json
import os
import shlex
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from click.testing import CliRunner

from tracecraft import tasks
from tracecraft.cli import cli
from tracecraft.cli.task import task
from tracecraft.cli.team import _setup, team
from tracecraft.store import store_from_config

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Local teams require POSIX")
GOAL = "Check the checkout API."


def start(*options, name="checkout", goal=GOAL, fail=False):
    result = CliRunner().invoke(team, ["start", name, "--goal", goal, *options, "--json"])
    if fail:
        assert result.exit_code != 0 and "Error:" in result.output
        return result.output
    assert result.exit_code == 0, result.output or result.exception
    return json.loads(result.output)


def test_start_defaults_do_not_read_or_change_active_configuration(monkeypatch):
    previous = Path(".tracecraft.json")
    previous.write_text("invalid")
    monkeypatch.setenv("TRACECRAFT_CONFIG", "not-an-absolute-path")
    monkeypatch.setenv("TRACECRAFT_AGENT", "wrong")
    row = start()
    root = Path.home().resolve() / ".tracecraft/teams/checkout"
    assert Path(row["directory"]) == root
    assert previous.read_text() == "invalid"
    assert not (Path.home() / ".tracecraft/config.json").exists()
    assert row["created"] and row["status"] == "assigned" and row["next_agent"] == "codex"
    for role, agent in (("developer", "codex"), ("reviewer", "claude")):
        profile = Path(row[role + "_profile"])
        assert profile.parent == root / "profiles"
        cfg = json.loads(profile.read_text())
        assert cfg == dict(
            backend="local", project="checkout", bucket=str(root / "data"), agent_id=agent
        )
        assert row[role] == agent
        assert shlex.split(row["commands"][role])[:3] == [
            f"TRACECRAFT_CONFIG={profile}",
            f"TRACECRAFT_AGENT={agent}",
            "tracecraft",
        ]
        store = store_from_config(cfg)
        assert store.get_json(f"agents/{agent}.json")["status"] == "configured"
        result = tasks.show(store, row["task"])
        assert (result["assignee"], result["reviewer"], result["brief"]) == (
            "codex",
            "claude",
            GOAL,
        )
    for entry in (root, *root.rglob("*")):
        assert entry.stat().st_mode & 0o077 == 0


def test_custom_roles_round_trip_and_restart_without_mutation(tmp_path):
    root = tmp_path.resolve() / "our team's $(false)"
    args = ["--directory", str(root), "--developer", "alex", "--reviewer", "qa"]
    row = start(*args)
    for command in row["commands"].values():
        assert shlex.split(command)[0].split("=", 1)[1].startswith(str(root))
        assert GOAL not in command

    def invoke(role, *options, fail=False):
        profile = row[role + "_profile"]
        env = {"TRACECRAFT_CONFIG": profile}
        result = CliRunner().invoke(task, [*options, "--json"], env=env)
        if fail:
            assert result.exit_code and "Only the" in result.output
            return
        assert result.exit_code == 0, result.output or result.exception
        return json.loads(result.output)

    invoke("reviewer", "start", row["task"], fail=True)
    invoke("developer", "start", row["task"])
    submission = invoke(
        "developer", "submit", row["task"], "--note", "Ready", "--evidence", "All tests passed"
    )
    assert submission["next_agent"] == "qa"
    args_review = [
        "review",
        row["task"],
        "--submission",
        submission["submission"]["id"],
        "--approve",
        "--note",
        "Verified",
    ]
    invoke("developer", *args_review, fail=True)
    invoke("reviewer", *args_review)
    before = snapshot(root)
    assert start(*args) == {**row, "created": False, "status": "approved", "next_agent": None}
    start(*args, goal="Different task", fail=True)
    start("--directory", str(root), fail=True)
    assert snapshot(root) == before


def snapshot(root):
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "options",
    [
        {"name": "../escape"},
        {"name": "bad/name"},
        {"goal": "   "},
        {"goal": "text\nhere"},
        {"goal": "password=example"},
        {"goal": "x" * 2049},
    ],
)
def test_reject_invalid_spec_before_creating_storage(tmp_path, options):
    root = tmp_path.resolve() / "data"
    start("--directory", str(root), fail=True, **options)
    assert not root.exists()


@pytest.mark.parametrize(
    "reviewer", ["CODEX", "name with spaces", "_broadcast", "a/b", "", "啟" * 70]
)
def test_reject_ambiguous_reviewers(reviewer):
    start("--reviewer", reviewer, fail=True)
    assert not (Path.home() / ".tracecraft").exists()


@pytest.mark.parametrize(
    "case", ["link", "parent_link", "public", "writable_parent", "git", "unrelated", "traversal"]
)
def test_decline_unsafe_directories(tmp_path, case):
    base = tmp_path.resolve()
    root = base / "team"
    if case in ("link", "parent_link"):
        other = base / "other"
        other.mkdir(mode=0o700)
        root.symlink_to(other)
        if case == "parent_link":
            root = root / "sub"
    elif case == "public":
        root.mkdir()
        root.chmod(0o755)
    elif case == "writable_parent":
        root.mkdir()
        root.chmod(0o777)
        root = root / "sub"
    elif case == "git":
        (base / ".git").mkdir()
    elif case == "unrelated":
        root.mkdir(mode=0o700)
        (root / "keep").write_text("preserve")
    else:
        root = base / "child" / ".." / "unsafe"
    before = set(base.rglob("*"))
    start("--directory", str(root), fail=True)
    assert set(base.rglob("*")) == before


@pytest.mark.parametrize("target", ["profiles/developer.json", "data", "data/checkout", "profiles"])
@pytest.mark.parametrize("change", ["mode", "link"])
def test_refuse_insecure_retry(tmp_path, target, change):
    root = tmp_path.resolve() / "team"
    args = ["--directory", str(root)]
    start(*args)
    item = root / target
    if change == "mode":
        item.chmod(0o755 if item.is_dir() else 0o644)
    else:
        moved = tmp_path / "moved"
        item.rename(moved)
        item.symlink_to(moved)
    before = snapshot(tmp_path)
    start(*args, fail=True)
    assert snapshot(tmp_path) == before


def test_concurrent_starts_create_one_assignment(tmp_path):
    root = tmp_path.resolve() / "pair"
    barrier = Barrier(4)

    def setup(_):
        barrier.wait(timeout=5)
        return _setup(root, "api", "dev", "reviewer", GOAL)

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(setup, range(4)))
    assert sum(r["created"] for r in rows) == 1
    assert [p.name for p in (root / "data/api/tasks/api").iterdir()] == ["00000001.json"]


def test_generated_resume_command_finds_the_assignment(tmp_path):
    runner = CliRunner()
    root = tmp_path.resolve() / "two agents"
    result = runner.invoke(
        cli, ["team", "start", "api", "--goal", GOAL, "--directory", str(root), "--json"]
    )
    assert result.exit_code == 0, result.exception
    setup = json.loads(result.output)
    profile, label, executable, *argv = shlex.split(setup["commands"]["developer"])
    assert executable == "tracecraft"
    env = dict(v.split("=", 1) for v in (profile, label))
    result = runner.invoke(cli, argv, env=env)
    assert result.exit_code == 0, result.exception
    report = json.loads(result.output)
    assert report["agent"] == setup["developer"]
    assert report["report"]["id"] == "api"
    assert report["report"]["next_action"] == GOAL
    assert report["state"] == "ready"
    result = runner.invoke(cli, ["team", "start", "api", "--goal", GOAL, "--directory", str(root)])
    assert result.exit_code == 0, result.exception
    for line in setup["commands"].values():
        assert line in result.output


def test_tampered_profile_cannot_be_repaired_or_redirected(tmp_path):
    root = tmp_path.resolve() / "private"
    args = ["--directory", str(root)]
    row = start(*args)
    profile = Path(row["reviewer_profile"])
    cfg = json.loads(profile.read_text())
    cfg["bucket"] = str(tmp_path / "redirected")
    profile.write_text(json.dumps(cfg))
    before = snapshot(root)
    start(*args, fail=True)
    assert snapshot(root) == before
    assert not (tmp_path / "redirected").exists()
