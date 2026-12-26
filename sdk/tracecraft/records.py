"""Small, provider-independent records shared by the CLI, demo and read-only tools."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import uuid
from pathlib import Path

import click

from tracecraft.protocol import MEMORY_BYTES, append_key, normalize_step_id, now_iso

HISTORY_ROOT = "memory/_history/"
MAX_LINKS = 8


def _has_checkout(path: Path) -> bool:
    if "GIT_DIR" in os.environ or "GIT_WORK_TREE" in os.environ:
        return True
    for root in (path, *path.parents):
        try:
            (root / ".git").lstat()  # Worktrees use a file. A broken link is also an error.
        except FileNotFoundError:
            continue
        return True
    return False


def checkout(path: Path | None, *, strict=False) -> dict:
    """Inspect only a caller-selected path. Task writes must distinguish Git errors from no repo."""
    if path is None:
        return {}
    try:
        if strict and not _has_checkout(path):
            return {}

        def git(*args):
            return subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                cwd=path,
                capture_output=True,
                timeout=3,
                check=True,
            ).stdout.strip()

        head = git("rev-parse", "--verify", "HEAD").decode("ascii")
        dirty = bool(git("status", "--porcelain", "--untracked-files=normal"))
        return {"revision": head, "dirty": dirty}
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        if strict:
            raise click.ClickException(
                "Could not inspect Git. Verify HEAD and git status before retrying."
            ) from exc
        return {}


def revision_check(record: dict, current: dict) -> str:
    if not record.get("revision") or not current.get("revision"):
        return "unknown"
    if record["revision"] != current["revision"]:
        return "changed"
    if current.get("dirty") or record.get("dirty"):
        return "dirty"
    return (
        "matches" if record.get("dirty") is False and current.get("dirty") is False else "unknown"
    )


def memory_path(key: str) -> str:
    if not isinstance(key, str) or not key.strip():
        raise click.ClickException("Key cannot be empty")
    if "/" in key or "\\" in key or not key.isprintable():
        raise click.ClickException("Memory keys use dots. Slashes and controls are not allowed.")
    parts = key.split(".")
    if parts[0] == "_history":
        raise click.ClickException("The '_history' key namespace is reserved for version snapshots")
    if not all(p.strip() for p in parts):
        raise click.ClickException("Empty memory key segments are not allowed.")
    return "memory/" + "/".join(parts) + ".json"


def history_prefix(key):
    return HISTORY_ROOT + memory_path(key)[len("memory/") : -len(".json")] + "/"


def fingerprint(record: dict) -> str:
    """Detect changed contents, including legacy facts without a version field."""
    return hashlib.sha256(
        json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def remember(
    store,
    agent,
    key,
    value,
    *,
    source=None,
    revision=None,
    version=None,
    create_only=False,
    expected=None,
):
    path = memory_path(key)
    doc = {
        "value": value,
        "set_by": agent,
        "set_at": now_iso(),
        "version": version or uuid.uuid4().hex,
        **(revision or {}),
    }
    if source:
        doc["source"] = source
    # All backends use the same indented JSON. The snapshot includes every
    # field of the live object, plus the key. Check it before either write.
    snapshot = {"key": key, **doc}
    if len(json.dumps(snapshot, indent=2).encode()) > MEMORY_BYTES:
        raise click.ClickException(
            "Memory exceeds 64 KiB including metadata. Shorten the value or source."
        )
    # The live object is authoritative. Interrupted writes can leave extra snapshots.
    store.put_json(append_key(history_prefix(key), agent), snapshot)
    if create_only:
        store.put_json(path, doc, if_none_match=True)
    elif expected is not None:
        from tracecraft.s3 import PreconditionFailed

        try:
            store.replace_json(path, doc, expected=expected)
        except PreconditionFailed as exc:
            raise click.ClickException(
                "Decision changed. Verify the latest value before retrying."
            ) from exc
    else:
        store.put_json(path, doc)


def acquire(store, sid, agent):
    """One conditional create decides ownership on S3. A missing status never frees it."""
    now = now_iso()
    store.put_json(
        f"steps/{sid}/claim.json", {"agent": agent, "claimed_at": now}, if_none_match=True
    )
    store.put_json(
        f"steps/{sid}/status.json", {"status": "in_progress", "agent": agent, "started_at": now}
    )


def finish(
    store,
    step_id,
    agent,
    *,
    state,
    note,
    next_agent,
    next_action,
    memory_keys=(),
    revision=None,
    changed_files=None,
    force=False,
):
    """Preserve the v2 shape. A shared ID lets readers reject a previous handoff after a crash."""
    sid = normalize_step_id(step_id)
    prefix = f"steps/{sid}/"
    claim = store.get_json(prefix + "claim.json")
    if claim and claim.get("agent") not in (None, agent) and not force:
        raise click.ClickException(
            f"Step {step_id} is claimed by '{claim['agent']}', not '{agent}'. "
            "Pass --force to complete it anyway (e.g. if the claim-holder crashed)."
        )
    if len(memory_keys) > MAX_LINKS:
        raise click.ClickException(f"At most {MAX_LINKS} memory links per handoff.")
    refs = {}
    for key in dict.fromkeys(memory_keys):
        fact = store.get_json(memory_path(key))
        if not isinstance(fact, dict) or not isinstance(fact.get("value"), str):
            raise click.ClickException(f"Missing or invalid memory key: {key}")
        refs[key] = fingerprint(fact)

    now = now_iso()
    operation = uuid.uuid4().hex
    existing = store.get_json(prefix + "status.json") or {}
    status = {
        "status": state,
        "agent": agent,
        "started_at": existing.get("started_at", now),
        "handoff_id": operation,
    }
    if next_agent:
        status["next_agent"] = next_agent
    if state == "complete":
        status["completed_at"] = now
    doc = {
        "schema": 2,
        "handoff_id": operation,
        "from_agent": agent,
        "from_step": step_id,
        "next_agent": next_agent,
        "state": state,
        "next_action": next_action,
        "note": note,
        "created_at": now,
        **(revision or {}),
    }
    if refs:
        doc["memory_refs"] = refs
    if changed_files is not None:
        doc["changed_files"] = changed_files
    store.put_json(prefix + "status.json", status)
    store.put_json(prefix + "handoff.json", doc)
