"""Delegated work. A single conditional append commits a transition on S3."""

import json
import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from uuid import uuid4

import click

from tracecraft.context import read_step
from tracecraft.protocol import normalize_step_id, now_iso
from tracecraft.records import MAX_LINKS, checkout, fingerprint, memory_path, revision_check
from tracecraft.validation import actor as _actor, require as _require, text as _text
from tracecraft.s3 import PreconditionFailed

_TASK = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}")
_EVENT = re.compile(r"(\d{8})(?:-[0-9a-f]{32})?\.json")
_MAX_BYTES = 64 * 1024


def _id(value):
    name = normalize_step_id(_text(value, 80))
    _require(_TASK.fullmatch(name), "Use letters, digits, dashes and underscores for task IDs.")
    return name


def _links(keys):
    _require(len(keys) <= MAX_LINKS, f"At most {MAX_LINKS} linked decisions.")
    for key in keys:
        memory_path(_text(key, 160))


def _transition(prev, event):
    """Validate both prospective and historical transitions before using their fields."""
    status, actor = event["status"], _actor(event["actor"])
    before = prev.get("status")
    _require(event["previous"] == prev.get("head"), "Task history diverged.")
    row = {
        **prev,
        "task": event["task"],
        "status": status,
        "version": prev.get("version", 0) + 1,
        "updated_at": _text(event["at"], 64),
        "head": fingerprint(event),
    }
    if status == "assigned":
        _require(not prev, "Task already exists.")
        worker, reviewer = _actor(event["assignee"]), _actor(event["reviewer"])
        _require(worker.casefold() != reviewer.casefold(), "Choose an independent reviewer.")
        deps = event["depends_on"]
        _require(
            isinstance(deps, list) and len(deps) <= 16 and all(_id(d) == d for d in deps),
            "Expected up to 16 valid dependencies.",
        )
        _require(event["task"] not in deps, "A task cannot depend on itself.")
        return dict(
            row,
            assigned_by=actor,
            assignee=worker,
            reviewer=reviewer,
            next_agent=worker,
            brief=_text(event["brief"]),
            depends_on=deps,
        )

    _require(prev, "Delegate this task first.")
    if status == "in_progress":
        _require(actor == prev["assignee"], "Only the assignee can start this task.")
        _require(before == "assigned", "Task already started.")
        return row
    if status == "submitted":
        _require(actor == prev["assignee"], "Only the assignee can submit this task.")
        _require(before in ("in_progress", "changes_requested"), "Start the task or await review.")
        refs = event["memory_refs"]
        _require(isinstance(refs, dict), "Invalid memory links.")
        _links(refs)
        _require(
            all(re.fullmatch("[0-9a-f]{64}", digest) for digest in refs.values()),
            "Invalid memory link.",
        )
        submission = {
            "id": row["head"],
            "note": _text(event["note"]),
            "evidence": _text(event["evidence"]),
            "memory_refs": refs,
        }
        if "revision" in event:
            _require(
                re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", event["revision"]),
                "Invalid revision.",
            )
            submission.update(revision=event["revision"], dirty=False)
        row.pop("review", None)
        return dict(row, submission=submission, next_agent=prev["reviewer"])

    _require(status in ("approved", "changes_requested"), "Invalid review outcome.")
    _require(actor == prev["reviewer"], "Only the assigned reviewer can decide.")
    _require(before == "submitted", "No submission awaits review.")
    _require(
        event["submission"] == prev["submission"]["id"],
        "Stale submission. Read the latest task first.",
    )
    return dict(
        row,
        review={"submission": event["submission"], "note": _text(event["note"])},
        next_agent=None if status == "approved" else prev["assignee"],
    )


def _read(store, key):
    try:
        return store.get_json(key, max_bytes=_MAX_BYTES)
    except (TypeError, ValueError) as exc:
        raise click.ClickException("Invalid or oversized record.") from exc


def _load(store, name, *, keys=None, required=True):
    prefix = f"tasks/{name}/"
    if keys is None:
        keys = store.list_keys(prefix)
    row = {}
    for sequence, key in enumerate(sorted(keys), 1):
        match = _EVENT.fullmatch(key.removeprefix(prefix))
        _require(
            key.startswith(prefix) and match and int(match[1]) == sequence,
            "Competing or missing task events. Stop and inspect the history.",
        )
        event = _read(store, key)
        _require(isinstance(event, dict) and event.get("task") == name, "Invalid task event.")
        try:
            row = _transition(row, event)
        except (KeyError, TypeError, ValueError) as exc:
            raise click.ClickException("Malformed task history.") from exc
    _require(row or not required, f"Unknown task {name}.")
    return row


def _fact(store, key):
    doc = _read(store, memory_path(key))
    if isinstance(doc, dict) and isinstance(doc.get("value"), str):
        return fingerprint(doc)
    return None


def _changed(store, row):
    refs = row.get("submission", {}).get("memory_refs", {})
    return [key for key, old in refs.items() if _fact(store, key) != old]


def _blocked(store, row):
    """Recheck transitive prerequisites, visiting shared ancestors only once."""
    blocked = []
    stack = [(name, False) for name in reversed(row["depends_on"])]
    visiting, done = {row["task"]}, set()
    while stack:
        name, leaving = stack.pop()
        if leaving:
            visiting.remove(name)
            done.add(name)
        elif name not in done:
            _require(name not in visiting, "Dependency cycle. Check the project records.")
            visiting.add(name)
            stack.append((name, True))
            dep = _load(store, name)
            if dep["status"] != "approved" or _changed(store, dep):
                blocked.append(name)
            else:
                stack.extend((d, False) for d in reversed(dep["depends_on"]))
    return blocked


def directed_task(store, task, agent):
    """Check routing before following a dependency or reading linked decisions."""
    row = _load(store, _id(task), required=False)
    _require(
        row
        and (
            row["next_agent"] == agent
            or (row["status"] == "approved" and agent in (row["assignee"], row["reviewer"]))
        ),
        "Task unavailable for this agent.",
    )
    return dict(row, blocked_by=_blocked(store, row))


def show(store, task):
    row = _load(store, _id(task))
    row["blocked_by"] = _blocked(store, row)
    if "submission" in row:
        row["changed_keys"] = _changed(store, row)
        row["revision_check"] = revision_check(row["submission"], checkout(Path.cwd()))
    return row


def iter_tasks(store, *, keys=None):
    """Replay each task from one shared listing, rejecting divergent histories."""
    groups = {}
    if keys is None:
        keys = store.list_keys("tasks/")
    for key in keys:
        parts = key.split("/")
        if len(parts) == 3 and _TASK.fullmatch(parts[1]):
            groups.setdefault(parts[1], []).append(key)
    for name, history in sorted(groups.items()):
        yield _load(store, name, keys=history)


def list_tasks(store, agent=None):
    """Optionally restrict to work currently awaiting this agent."""
    return [
        {k: row[k] for k in ("task", "status", "next_agent", "brief")}
        for row in iter_tasks(store)
        if agent is None or row["next_agent"] == agent
    ]


def impact(store, key):
    """Compare latest submission and handoff pins with one live decision.

    Only follow explicit links. A matching pin on a task does not clear drift
    inherited through its dependencies. No checkout, inbox or transcript reads.
    """
    path = memory_path(key)
    live = _read(store, path)
    report = {"key": key, "state": "missing" if live is None else "invalid"}
    digest = None
    if isinstance(live, dict) and isinstance(live.get("value"), str):
        digest = fingerprint(live)
        report.update(state="confirmed", value=live["value"])
        for field in ("source", "version"):
            if isinstance(live.get(field), str):
                report[field] = live[field]

    def compare(pin):
        if digest is None:
            return report["state"]
        return "unchanged" if pin == digest else "changed"

    rows = {row["task"]: row for row in iter_tasks(store)}
    graph = TopologicalSorter({name: row["depends_on"] for name, row in rows.items()})
    affected = {}
    try:
        for name in graph.static_order():
            _require(name in rows, f"Missing dependency {name}. Check the project records.")
            row = rows[name]
            via = [dep for dep in row["depends_on"] if dep in affected]
            pin = row.get("submission", {}).get("memory_refs", {}).get(key)
            if not pin and not via:
                continue
            state = compare(pin) if pin else None
            affected[name] = {
                "task": name,
                "status": row["status"],
                "relation": "direct" if pin else "indirect",
                "pin": state,
                "via": via,
                "needs_review": state not in (None, "unchanged")
                or any(affected[dep]["needs_review"] for dep in via),
            }
    except CycleError as exc:
        raise click.ClickException("Dependency cycle. Check the project records.") from exc

    class BoundedSteps:
        def get_json(self, path):
            return _read(store, path)

    handoffs, warnings = [], []
    reader = BoundedSteps()
    for entry in sorted(store.list_keys("steps/")):
        match = re.fullmatch(r"steps/([^/]+)/handoff\.json", entry)
        if not match or not match[1].strip() or normalize_step_id(match[1]) != match[1]:
            continue
        step = read_step(reader, match[1], {})
        if not step["handoff"]:
            warnings.append({"step": step["step"], "warnings": step["warnings"]})
            continue
        pin = step["handoff"].get("memory_refs", {}).get(key)
        if pin:
            handoffs.append({"step": step["step"], "status": step["status"], "pin": compare(pin)})
    _require(_read(store, path) == live, "Decision changed during inspection. Run impact again.")
    return dict(report, tasks=list(affected.values()), handoffs=handoffs, warnings=warnings)


def advance(store, cfg, task, status, *, memory_keys=(), **data):
    name, actor = _id(task), _actor(cfg["agent_id"])
    is_hf = cfg.get("backend") == "hf"
    if is_hf:
        _require(
            store.bucket_privacy() is True, "Task writes require a verified private HF bucket."
        )
    prev = _load(store, name, required=status != "assigned")
    if status == "assigned":
        data["depends_on"] = list(dict.fromkeys(_id(d) for d in data["depends_on"]))
    if status == "submitted":
        _require(actor == prev["assignee"], "Only the assignee can submit this task.")
        _links(memory_keys)
        current = checkout(Path.cwd(), strict=True)
        _require(
            not current.get("dirty"),
            "Review requires a clean working tree matching the implementation.",
        )
        if current:
            data["revision"] = current["revision"]
        data["memory_refs"] = {k: _fact(store, k) for k in dict.fromkeys(memory_keys)}
        _require(all(data["memory_refs"].values()), "Missing or invalid linked decision.")
    event = dict(
        task=name, actor=actor, at=now_iso(), previous=prev.get("head"), status=status, **data
    )
    row = _transition(prev, event)
    _require(len(json.dumps(event, indent=2).encode()) <= _MAX_BYTES, "Task event exceeds 64 KiB.")
    if status == "assigned":
        # Requiring earlier assignments prevents cycles without a graph traversal.
        for dep in row["depends_on"]:
            _load(store, dep)
    elif status != "changes_requested":
        blocked = _blocked(store, row)
        _require(not blocked, "Blocked by " + ", ".join(blocked))
    if status == "approved":
        submission = row["submission"]
        current = checkout(Path.cwd(), strict=True)
        if current or "revision" in submission:
            _require(
                "revision" in submission,
                "Submission has no Git revision. Request a new submission from a clean checkout.",
            )
            _require(
                revision_check(submission, current) == "matches",
                "Review the submitted revision in a clean checkout.",
            )
        _require(not _changed(store, row), "Linked decision changed. Request changes and resubmit.")

    # S3 serializes sibling appends on one key. HF lacks conditional writes. Retain
    # both versions on conflict so a later read fails closed instead of picking one.
    suffix = "-" + uuid4().hex if is_hf else ""
    key = f"tasks/{name}/{row['version']:08d}{suffix}.json"
    try:
        store.put_json(key, event, if_none_match=True)
    except PreconditionFailed as exc:
        raise click.ClickException("A competing update won. Read the task again.") from exc
    return row
