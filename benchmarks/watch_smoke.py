"""Run python -BI benchmarks/watch_smoke.py with an installed Tracecraft SDK and Git.

Two synthetic handoffs on one local POSIX machine. No providers, network, existing
repository or profiles. All Git worktrees, team data and journals are disposable.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path


CLI = (sys.executable, "-BI", "-m", "tracecraft.cli")
TASK = "checkout"
INTERVAL_S = 1
LEAD_S = 0.5
WATCH = ("watch", "--once", "--task", TASK, "--interval", str(INTERVAL_S), "--timeout")
DEV, QA = "developer", "reviewer"
LIMIT_MS = 15_000


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(root):
    home = root / "home"
    team = root / "team"
    home.mkdir()
    (root / DEV).mkdir()
    env = {
        "PATH": os.defpath,
        "HOME": str(home),
        "TMPDIR": str(root),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "HF_HUB_OFFLINE": "1",
        "AWS_EC2_METADATA_DISABLED": "true",
    }

    def options(role):
        child = env.copy()
        if role:
            child["TRACECRAFT_CONFIG"] = str(team / "profiles" / f"{role}.json")
        return dict(
            cwd=root / role if role else root,
            env=child,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def invoke(role, *args):
        result = subprocess.run(args, **options(role), timeout=20)
        check(result.returncode == 0, f"{args[0]} failed: {result.stderr.strip()}")
        return result.stdout.strip()

    def cli(role, *args):
        return json.loads(invoke(role, *CLI, *args, "--json"))

    def git(role, *args):
        return invoke(role, "git", *args)

    def commit(units):
        (root / DEV / "units.txt").write_text(units + "\n", encoding="utf-8")
        git(DEV, "add", "units.txt")
        git(
            DEV,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=dev@example.invalid",
            "commit",
            "--no-gpg-sign",
            "-qm",
            units,
        )
        return git(DEV, "rev-parse", "HEAD")

    def submit(units, revision):
        # Start an actual waiting process, and reject a cold-start replay as a timing sample.
        watcher = subprocess.Popen((*CLI, *WATCH, str(LIMIT_MS / 1000), "--json"), **options(QA))
        try:
            time.sleep(LEAD_S)
            check(watcher.poll() is None, "Watcher exited before submission")
            started = time.monotonic()
            row = cli(
                DEV,
                "task",
                "submit",
                TASK,
                "--note",
                "Updated checkout units",
                "--evidence",
                f"units.txt contains {units}",
                "--memory-key",
                "price.units",
            )
            output, error = watcher.communicate(timeout=20)
            elapsed_ms = (time.monotonic() - started) * 1000
        finally:
            if watcher.poll() is None:
                watcher.kill()
                watcher.communicate()
        check(watcher.returncode == 0, f"Watcher failed: {error.strip()}")
        event = json.loads(output)
        check(event["event"] == "task", "No submission notification before timeout")
        check(
            event["trigger"] in ("interval", "filesystem") and event["scans"] > 1,
            "Watcher did not scan before submission. Retry on an idle system.",
        )
        submission = row["submission"]["id"]
        check(
            event["outcome"] == "notified"
            and event["status"] == "submitted"
            and event["task"] == TASK
            and event["head"] == row["head"]
            and event["submission"] == submission
            and event["revision"] == revision,
            "Incorrect notification",
        )
        detection_ms = (
            1000
            * (
                datetime.fromisoformat(event["detected_at"])
                - datetime.fromisoformat(row["updated_at"])
            ).total_seconds()
        )
        check(0 <= detection_ms < LIMIT_MS, f"Local detection outside target: {detection_ms} ms")
        restart = cli(QA, *WATCH, "0")
        check(restart["event"] == "timeout" and restart["scans"] == 1, "Duplicate after restart")
        return submission, dict(
            trigger=event["trigger"],
            scans=event["scans"],
            detection_ms=round(detection_ms, 3),
            submit_to_exit_ms=round(elapsed_ms, 3),
        )

    git(DEV, "init", "-q", "--template=")
    revision = commit("dollars")
    git(DEV, "worktree", "add", "-q", "--detach", str(root / QA), revision)
    created = cli(
        None,
        "team",
        "start",
        TASK,
        "--directory",
        str(team),
        "--developer",
        "dev",
        "--reviewer",
        "qa",
        "--goal",
        "Use integer cents",
    )
    check(created["created"] and created["status"] == "assigned", "Team creation failed")
    assignment = cli(DEV, "resume", "--overview")
    check(assignment["report"]["status"] == "assigned", "Overview changed or missed assignment")
    check(cli(DEV, "task", "start", TASK)["status"] == "in_progress", "Start failed")
    invoke(DEV, *CLI, "memory", "set", "price.units", "Use integer cents")
    samples = []
    previous = None
    for units in ("dollars", "cents"):
        if previous:
            revision = commit(units)
        submission, sample = submit(units, revision)
        check(submission != previous, "Resubmission reused the first ID")
        if previous:
            old = cli(QA, "resume", "--overview")
            check(
                old["state"] == "verify" and "revision_changed" in old["reasons"],
                "Reviewer received ready guidance on a stale checkout",
            )
            git(QA, "checkout", "-q", "--detach", revision)

        overview = cli(QA, "resume", "--overview")
        report = overview["report"]
        check(
            overview["agent"] == "qa"
            and overview["selection"] == "single"
            and overview["state"] == "ready"
            and report["id"] == TASK
            and report["submission_id"] == submission
            and report["revision"] == revision
            and report["revision_check"] == "matches"
            and report["memory"][0]["key"] == "price.units"
            and report["memory"][0]["state"] == "unchanged"
            and report["evidence"] == f"units.txt contains {units}",
            "Incomplete overview",
        )
        pending = cli(QA, "task", "show", TASK)
        check(
            pending["status"] == "submitted" and pending["submission"]["id"] == submission,
            "Unexpected unattended transition",
        )
        # The reviewer reads its own checkout and decides explicitly against the exact ID.
        actual = (root / QA / "units.txt").read_text(encoding="utf-8").strip()
        approve = actual == "cents"
        check(approve == bool(previous), "Unexpected fixture revision")
        decision = "approved" if approve else "changes_requested"
        note = "Verified cents" if approve else "Replace dollars with cents"
        review = cli(
            QA,
            "task",
            "review",
            TASK,
            "--submission",
            submission,
            "--approve" if approve else "--request-changes",
            "--note",
            note,
        )
        notice = cli(DEV, *WATCH, "0")
        check(
            review["status"] == notice["status"] == decision
            and notice["submission"] == submission
            and notice["head"] == review["head"],
            "Developer did not receive the review",
        )
        result = cli(DEV, "resume", "--overview", "--task", TASK)
        check(
            result["report"]["review"] == note
            and result["report"]["status"] == decision
            and result["state"] == ("done" if approve else "ready"),
            "Missing review in overview",
        )
        samples.append(dict(sample, decision=decision))
        previous = submission
    for role in (DEV, QA):
        check(cli(role, "team", "usage")["count"] == 0, "Unexpected provider reservation")
    return {
        "scope": "Two synthetic local handoffs on this machine. No model or remote latency.",
        "watch_interval_seconds": INTERVAL_S,
        "sleep_before_launching_submit_seconds": LEAD_S,
        "detection_ms": "Task updated_at to watcher detected_at (wall clock, before journal/output).",
        "submit_to_exit_ms": "Elapsed from launching task submit until both CLIs exit (monotonic).",
        "local_detection_target_ms": LIMIT_MS,
        "samples": samples,
        "duplicate_notifications_on_restart": 0,
        "unattended_transitions": 0,
        "provider_reservations": 0,
        "final_status": result["report"]["status"],
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="tracecraft-watch-") as directory:
        summary = run(Path(directory).resolve())
    print(json.dumps(summary, indent=2))
