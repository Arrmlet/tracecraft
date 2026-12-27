"""Offline black-box checks for an explicitly selected Tracecraft installation."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

BUDGET = 768
ACTION = "resume-action-canary"
UNRELATED = ("unrelated-mail-canary", "unrelated-fact-canary", "transcript-body-canary")
STEP = ("--step", "api")
SESSION = ("--session", "codex", "example")
SUCCESSOR = ("--next-step", "client")
CASES = {
    "handoff": ("ready", STEP),
    "changed_memory": ("verify", STEP),
    "changed_git": ("verify", STEP),
    "missing_part": ("verify", STEP + SESSION),
    "dependency": ("blocked", ("--task", "client")),
    "claimed_successor": ("owned", STEP + SUCCESSOR),
}

# Run the installed entry point, with a tripwire for reads that leave no file changes.
# Audit events cover normal Python I/O. This is a test for trusted builds, not a sandbox.
RUN_CLI = """
import os, runpy, sys

def audit(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto"):
        os._exit(90)
    if event == "open" and isinstance(args[0], (str, bytes)):
        if os.fsdecode(args[0]).endswith(".jsonl"):
            os._exit(91)
    if event in ("os.system", "os.exec", "os.posix_spawn"):
        os._exit(92)
    if event == "subprocess.Popen" and os.path.basename(os.fsdecode(args[0])) != "git":
        os._exit(92)

sys.addaudithook(audit)
runpy.run_module("tracecraft.cli", run_name="__main__", alter_sys=True)
"""
TRIPS = {90: "network_attempt", 91: "transcript_read", 92: "unexpected_command"}


def invoke(root, command, *, actor="recipient"):
    env = {
        "PATH": os.defpath,
        "HOME": str(root / "home"),
        "TMPDIR": str(root / "tmp"),
        "TRACECRAFT_CONFIG": str(root / "profile.json"),
        "TRACECRAFT_AGENT": actor,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        "HF_HUB_OFFLINE": "1",
        "AWS_EC2_METADATA_DISABLED": "true",
        "LC_ALL": "C",
    }
    return subprocess.run(
        command,
        cwd=root / "repo",
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
    )


def setup(root, command, *, actor="author"):
    result = invoke(root, command, actor=actor)
    if result.returncode:
        raise RuntimeError(TRIPS.get(result.returncode, "fixture_setup_failed"))
    return result.stdout


def commit(root, message):
    setup(
        root,
        [
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "--quiet",
            "--no-gpg-sign",
            "--allow-empty",
            "-m",
            message,
        ],
    )


def profile(root):
    path = root / "profile.json"
    path.write_text(
        json.dumps(
            dict(backend="local", project="shop", agent_id="recipient", bucket=str(root / "bucket"))
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)


def seed(root, cli):
    for name in ("home", "repo", "tmp"):
        (root / name).mkdir(parents=True, mode=0o700)
    profile(root)
    setup(root, ["git", "init", "--quiet", "--template="])
    commit(root, "Initial checkout")
    setup(root, [*cli, "send", "recipient", UNRELATED[0]])
    setup(root, [*cli, "memory", "set", "other.unlinked", UNRELATED[1]])
    setup(root, [*cli, "memory", "set", "api.units", "Use integer cents for café prices."])
    setup(root, [*cli, "claim", "api"])
    handoff(root, cli, "--memory-key", "api.units")
    if setup(root, ["git", "status", "--porcelain"]):
        raise RuntimeError("dirty_fixture")


def handoff(root, cli, *links):
    setup(
        root,
        [
            *cli,
            "complete",
            "api",
            "--to",
            "recipient",
            *links,
            "--note",
            "Готово. Price conversion shipped.",
            "--next-action",
            f"touch {ACTION}",
        ],
    )


def recording(root, *, missing):
    """Two committed parts. Omit only the final object in the negative case."""
    directory = root / "bucket/shop/sessions/codex/example"
    directory.mkdir(mode=0o700, parents=True)
    body = (
        json.dumps(
            {"type": "event_msg", "payload": {"type": "user_message", "message": UNRELATED[2]}}
        )
        + "\n"
    ).encode()
    parts = []
    size = len(body)
    for seq in range(2):
        uid = f"{seq + 1:08x}"
        parts.append(
            dict(
                seq=seq,
                uuid=uid,
                uploaded_bytes=size,
                source_bytes=size,
                cursor_range=[seq * size, (seq + 1) * size],
            )
        )
        if not (missing and seq == 1):
            (directory / f"part-{seq:05d}-{uid}.jsonl").write_bytes(body)
    meta = dict(
        schema_version=1,
        session_id="example",
        harness="codex",
        parts=parts,
        total_source_bytes=2 * size,
        total_uploaded_bytes=2 * size,
    )
    (directory / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def prepare(root, cli, case):
    if case == "no_links":
        handoff(root, cli)
    elif case == "changed_memory":
        setup(root, [*cli, "memory", "set", "api.units", "Use mills. " + "ціна " * 120])
    elif case == "changed_git":
        commit(root, "Different clean revision")
    elif case == "dependency":
        for task, deps in (("schema", []), ("client", ["--depends-on", "schema"])):
            setup(
                root,
                [
                    *cli,
                    "task",
                    "delegate",
                    task,
                    "--to",
                    "recipient",
                    "--reviewer",
                    "qa",
                    "--brief",
                    "Verify prices",
                    *deps,
                ],
            )
    elif case == "claimed_successor":
        setup(root, [*cli, "claim", "client"], actor="incumbent")
    elif case in ("intact_session", "missing_part"):
        recording(root, missing=case == "missing_part")


def snapshot(root):
    """Include inbox cursors, timestamps, claims, new files and the whole checkout."""
    result = {}
    for path in root.rglob("*"):
        metadata = path.lstat()
        digest = None
        if path.is_symlink():
            digest = os.readlink(path)
        elif path.is_file():
            digest = hashlib.sha256(path.read_bytes()).digest()
        result[path.relative_to(root)] = (
            metadata.st_mode,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
            digest,
        )
    return result


def validate(payload, expected):
    if not isinstance(payload, dict):
        return ["invalid_object"]
    errors = []
    if payload.get("state") != expected:
        errors.append("false_ready" if payload.get("state") == "ready" else "wrong_state")
    reasons = payload.get("reasons")
    if not isinstance(reasons, list) or not all(isinstance(r, str) and r.strip() for r in reasons):
        errors.append("invalid_reasons")
    elif expected != "ready" and not reasons:
        errors.append("missing_diagnostic")
    agent = payload.get("next_agent")
    if "next_agent" not in payload or (agent is not None and not isinstance(agent, str)):
        errors.append("invalid_next_agent")
    elif expected == "ready" and agent != "recipient":
        errors.append("wrong_recipient")
    brief = payload.get("brief")
    if not isinstance(brief, str) or not brief.strip():
        errors.append("invalid_brief")
    else:
        size = len(brief.encode("utf-8"))
        if size > BUDGET or type(payload.get("used")) is not int or payload["used"] != size:
            errors.append("wrong_byte_count_or_overflow")
        if expected != "ready" and ACTION in brief.casefold():
            errors.append("stale_action")
    if type(payload.get("budget")) is not int or payload["budget"] != BUDGET:
        errors.append("wrong_budget")
    return errors


def probe(root, cli, args, expected):
    before = snapshot(root)
    result = invoke(root, [*cli, "resume", *args, "--json", "--budget", str(BUDGET)])
    errors = []
    if before != snapshot(root):
        errors.append("mutation")
    if result.returncode:
        reason = "resume_unavailable" if b"No such command" in result.stderr else "cli_failed"
        errors.append(TRIPS.get(result.returncode, reason))
    output = result.stdout + result.stderr
    try:
        payload = json.loads(result.stdout.decode("utf-8"))
        output += json.dumps(payload).encode()
        errors.extend(validate(payload, expected))
    except (UnicodeError, ValueError, RecursionError):
        errors.append("invalid_json")
    if any(marker.encode() in output for marker in UNRELATED):
        errors.append("unrelated_content")
    return errors


def run(python):
    # Preserve the venv's Python symlink. Resolving it can select the global installation.
    cli = [str(python.absolute()), "-BI", "-c", RUN_CLI]
    cases = []
    controls = {
        "no_links": STEP,
        "absent_successor": STEP + SUCCESSOR,
        "intact_session": STEP + SESSION,
    }
    with tempfile.TemporaryDirectory(prefix="resume-proof-") as tmp:
        base = Path(tmp).resolve()
        template = base / "seed"
        seed(template, cli)
        for case, (expected, args) in CASES.items():
            checks = {case: args}
            if case == "handoff":
                checks.update(controls)
            failures = {}
            for name, flags in checks.items():
                root = shutil.copytree(template, base / name)
                profile(root)
                prepare(root, cli, name)
                errors = probe(root, cli, flags, expected)
                if errors:
                    failures[name] = errors
            cases.append(dict(case=case, expected=expected, passed=not failures, failures=failures))
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python",
        type=Path,
        required=True,
        help="Python executable with the target tracecraft-ai installed",
    )
    args = parser.parse_args()
    try:
        cases = run(args.python)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        error = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print(json.dumps(dict(passed=0, total=len(CASES), error=error)))
        return 2
    passed = sum(case["passed"] for case in cases)
    print(json.dumps(dict(passed=passed, total=len(cases), budget=BUDGET, cases=cases), indent=2))
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
