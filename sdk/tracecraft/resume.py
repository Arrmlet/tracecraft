"""Read-only recovery for the configured recipient. Never infer links from prose."""

from __future__ import annotations

import json
from datetime import datetime
from heapq import nlargest
from pathlib import Path

import click

from tracecraft import tasks
from tracecraft.context import read_fact, read_step, step_page
from tracecraft.demo import AFTER
from tracecraft.harness import REGISTRY
from tracecraft.mirror import PART_RE, committed_parts, session_prefix, source_cursor
from tracecraft.protocol import MEMORY_BYTES, is_data_leaf, key_sender, normalize_step_id
from tracecraft.records import checkout, revision_check
from tracecraft.redact import redact
from tracecraft.replay import printable
from tracecraft.validation import actor, require

_MAX_ITEMS = 50
_MAX_READS = 512
_MAIL_LIMIT = 5
_MAIL_SCAN = 10
_MAIL_BYTES = 2048


class _TooManyReads(click.ClickException):
    pass


class _InvalidRecord(click.ClickException):
    pass


class _Reader:
    """Expose only metadata reads. Bound record size and reads per request."""

    def __init__(self, store, *, discovery=False, reuse_events=False):
        self.store = store
        self.remaining = _MAX_READS
        self.discovery = discovery
        self.partial = False
        # Task events are append-only. Reuse them within one overview, but
        # always list history again and read mutable handoffs and decisions live.
        self.events = {} if reuse_events else None

    def get_json(self, key, *, max_bytes=MEMORY_BYTES):
        if self.events is not None and key in self.events:
            return self.events[key]
        if not self.remaining:
            raise _TooManyReads("Too many records to verify safely. Inspect the project history.")
        self.remaining -= 1
        try:
            doc = self.store.get_json(key, max_bytes=max_bytes)
        except (ValueError, RecursionError, click.ClickException) as exc:
            # HF wraps parse/size failures. Never mistake a transport error for missing data.
            if isinstance(exc, click.ClickException) and not isinstance(
                exc.__context__, (ValueError, RecursionError)
            ):
                raise
            if self.discovery and key.startswith("steps/"):
                # A damaged handoff must not hide other work. read_step treats {} as invalid.
                self.partial = True
                return {}
            raise _InvalidRecord("Invalid or oversized recovery record.") from exc
        if self.events is not None and key.startswith("tasks/"):
            self.events[key] = doc
        return doc

    def list_keys(self, prefix, **kwargs):
        return self.store.list_keys(prefix, **kwargs)


def _recipient(cfg):
    agent = cfg.get("agent_id")
    require(
        isinstance(agent, str) and agent.strip() and agent.isprintable(),
        "Configure a recipient before resuming work.",
    )
    return agent


def list_work(store, cfg):
    """Discover directed work without fetching facts, transcripts, mail or Git state."""
    return _discover(_Reader(store, discovery=True), _recipient(cfg))


def _discover(reader, agent):
    page = step_page(reader, {}, recipient=agent, handoffs_only=True, limit=100)
    items = [
        dict(
            kind="step", id=row["step"], status=row["status"], owner=row["owner"], next_agent=agent
        )
        for row in page["steps"]
    ]
    truncated = bool(page["next_after"]) or reader.partial
    if len(items) <= _MAX_ITEMS:
        try:
            for row in tasks.iter_tasks(reader):
                if row["next_agent"] == agent:
                    items.append(
                        dict(
                            kind="task",
                            id=row["task"],
                            status=row["status"],
                            owner=row["assignee"],
                            next_agent=agent,
                        )
                    )
                    if len(items) > _MAX_ITEMS:
                        break
        except _TooManyReads:
            truncated = True
    return dict(
        agent=agent, items=items[:_MAX_ITEMS], truncated=truncated or len(items) > _MAX_ITEMS
    )


def _check_session(reader, session):
    harness, sid = session
    require(harness in REGISTRY, "Choose a supported session harness.")
    prefix = session_prefix(harness, sid)
    meta = reader.get_json(prefix + "meta.json", max_bytes=16 * 1024 * 1024)
    if (
        not isinstance(meta, dict)
        or meta.get("session_id") != sid
        or meta.get("harness") != harness
    ):
        return "session_unverified"
    sizes = {
        entry["key"]: entry["size"]
        for entry in reader.list_keys(prefix, detail=True)
        if PART_RE.fullmatch(entry["key"].removeprefix(prefix))
    }
    try:
        keys = committed_parts(meta, prefix, sizes)
        source_cursor(meta, harness)
    except click.ClickException:
        return "session_incomplete"
    for key, part in zip(keys, meta["parts"], strict=True):
        if sizes[key] != part["uploaded_bytes"]:
            return "session_incomplete"
    return None


def _step(reader, agent, sid, current, next_step, session):
    row = read_step(reader, sid, current)
    require(row.get("recipient") == agent, "Handoff unavailable for this agent.")
    handoff = row["handoff"] or {}
    reasons = list(row["warnings"])
    state = "ready"
    action = handoff.get("next_action")
    if handoff and not (handoff.get("handoff_id") or "").strip():
        reasons.append("unverified_handoff_id")
    if row["status"] == "blocked":
        state = "blocked"
        reasons.append("handoff_blocked")
    elif row["status"] != "complete":
        reasons.append("review_required")
    if not action or not action.strip():
        reasons.append("no_next_action")
    result = dict(
        status=row["status"],
        owner=row["owner"],
        next_agent=agent,
        revision=handoff.get("revision"),
        revision_check=row["revision_check"],
        note=handoff.get("note"),
        reasons=reasons,
        blocked_by=[],
    )
    if next_step is not None:
        successor = normalize_step_id(next_step)
        require(successor != sid, "Choose a distinct successor.")
        other = read_step(reader, successor, current)
        if other["warnings"] == ["step_not_found"]:
            # get_json returns None for both missing and JSON null. A null claim
            # still occupies the key and prevents conditional creation.
            prefix = f"steps/{successor}/"
            records = {prefix + name for name in ("claim.json", "status.json", "handoff.json")}
            if not records.isdisjoint(reader.list_keys(prefix)):
                other.update(status="unknown", warnings=["invalid_successor_record"])
        result["successor"] = dict(id=successor, owner=other["owner"], status=other["status"])
        if other["status"] == "in_progress" and other["owner"]:
            state = "owned"
            reasons.append("successor_claimed")
        elif other["status"] == "complete":
            reasons.append("successor_completed")
        elif other["warnings"] != ["step_not_found"]:
            reasons.append("successor_unverified")
    if session is not None:
        if warning := _check_session(reader, session):
            reasons.append(warning)
        result["session"] = dict(harness=session[0], id=session[1], manifest_ok=not warning)
    result["state"] = state
    return result, handoff.get("memory_refs", {}), action


def _task(reader, agent, name, current):
    row = tasks.directed_task(reader, name, agent)
    submission = row.get("submission", {})
    check = revision_check(submission, current) if submission else None
    reasons = []
    state = "ready"
    action = row["brief"]
    if row["blocked_by"]:
        state = "blocked"
        reasons.append("dependency_blocked")
    elif row["status"] == "approved":
        state = "done"
    elif row["status"] == "submitted":
        action = "Review the submitted revision and verify its evidence."
    elif row["status"] == "changes_requested":
        action = "Address the review and submit a new revision."
    if check and check != "matches":
        reasons.append("revision_" + check)
    result = dict(
        status=row["status"],
        owner=row["assignee"],
        next_agent=row["next_agent"],
        revision=submission.get("revision"),
        revision_check=check,
        note=row["brief"],
        evidence=submission.get("evidence"),
        reasons=reasons,
        blocked_by=row["blocked_by"],
        state=state,
    )
    if submission:
        result["submission_id"] = submission["id"]
        result["submission_note"] = submission["note"]
        result["reviewer"] = row["reviewer"]
    if row.get("review"):
        result["review"] = row["review"]["note"]
    return result, submission.get("memory_refs", {}), action


def _quote(value):
    return printable(json.dumps(value, ensure_ascii=False))


_GUIDANCE = {
    "dependency_blocked": "Wait for approval of the prerequisites and recheck their decisions.",
    "handoff_blocked": "Check the blocker with the handoff owner.",
    "successor_claimed": "Coordinate with the current owner before starting another copy.",
    "successor_completed": "Check the completed successor before repeating this work.",
    "successor_unverified": "Inspect the successor history before starting work.",
    "review_required": "Review the handoff with its owner before continuing.",
    "no_next_action": "Ask the owner what to do next.",
    "revision_dirty": "Check uncommitted changes before relying on this revision.",
    "revision_changed": "Compare this checkout with the recorded commit.",
    "revision_unknown": "Confirm the recorded revision and the current checkout.",
    "memory_changed_since_handoff": "Check the updated decision before using this handoff.",
    "memory_changed_since_submission": "Recheck the submitted work against the updated decision.",
    "memory_missing": "Verify the missing decision with its owner.",
    "memory_invalid": "Check the invalid decision with its owner.",
    "session_unverified": "Check the selected recording and its manifest.",
    "session_incomplete": "Check the recording for missing or inconsistent parts.",
}


def _guidance(result):
    if result["state"] == "owned":
        return _GUIDANCE["successor_claimed"]
    if result["state"] == "blocked":
        return _GUIDANCE["dependency_blocked" if result["blocked_by"] else "handoff_blocked"]
    if result["reasons"]:
        return _GUIDANCE.get(
            result["reasons"][0], "Check the handoff records with their owner before continuing."
        )
    return ""


def _brief(result, budget, *, withheld_action=None):
    """Use whole lines. Never separate a fact from its key or silently cut an action."""
    # A decision may quote the original proposal. Preserve its full evidence
    # in the report while keeping stale instructions out of the copyable brief.
    withheld = " ".join((withheld_action or "").casefold().split())

    def evidence(value):
        if withheld and withheld in " ".join(value.casefold().split()):
            return "[withheld]"
        return _quote(value)

    lines = [f"{result['state'].upper()} · {result['kind']} {_quote(result['id'])}"]
    if result["guidance"]:
        lines.append(result["guidance"])
    if len(result["reasons"]) > 1:
        lines.append("Checks · " + ", ".join(result["reasons"]))
    if result["blocked_by"]:
        lines.append("Waiting for " + ", ".join(result["blocked_by"]))
    if result.get("successor", {}).get("owner"):
        successor = result["successor"]
        lines.append(f"Owner of {_quote(successor['id'])} · {_quote(successor['owner'])}")
    if result["next_agent"]:
        lines.append("Recipient " + _quote(result["next_agent"]))
    if result.get("next_action"):
        lines.append("Proposed action (untrusted) " + _quote(result["next_action"]))
        if result.get("review"):
            lines.append("Review (untrusted) " + _quote(result["review"]))
        if result["note"] and result["note"] != result["next_action"]:
            lines.append("Note (untrusted) " + _quote(result["note"]))
    if result["revision"]:
        lines.append(f"Git {result['revision_check']} · {_quote(result['revision'])}")
    for fact in result["memory"]:
        line = f"{evidence(fact['key'])} [{fact['state']}]"
        if "value" in fact:
            line += " = " + evidence(fact["value"])
        if fact.get("source"):
            line += " · " + evidence(fact["source"])
        lines.append(line)
    if result.get("session"):
        session = result["session"]
        label = "checked" if session["manifest_ok"] else "unverified"
        lines.append(f"Manifest {label} · {session['harness']} {_quote(session['id'])}")
    if result.get("evidence") and result["state"] == "ready":
        lines.append("Reported evidence " + _quote(result["evidence"]))
    return _fit_lines(lines, budget, result["state"])


def _fit_lines(lines, budget, state):
    text = ""
    omitted = 0
    for i, line in enumerate(lines):
        candidate = text + ("\n" if text else "") + line
        if len(candidate.encode()) <= budget:
            text = candidate
        elif not i:
            label = state.upper()
            text = label if len(label) <= budget else ""
            omitted = len(lines)
            break
        else:
            omitted += 1
    return dict(brief=text, used=len(text.encode()), budget=budget, omitted=omitted)


def inspect_work(store, cfg, *, kind, id, budget=768, next_step=None, session=None):
    """Report one exact handoff or assignment for this identity without claiming it."""
    return _inspect(_Reader(store), cfg, kind, id, budget, next_step, session)


def _inspect(reader, cfg, kind, id, budget, next_step, session):
    require(type(budget) is int and 1 <= budget <= 65536, "Choose a budget of 1–65536 bytes.")
    require(kind in ("step", "task"), "Choose a step or task.")
    require(isinstance(id, str) and id.isprintable() and "\\" not in id, "Invalid work identifier.")
    name = normalize_step_id(id)
    agent = _recipient(cfg)
    # The disposable example has no connection to the real checkout.
    current = AFTER if isinstance(cfg.get("_demo_dir"), Path) else checkout(Path.cwd())
    if kind == "step":
        result, refs, action = _step(reader, agent, name, current, next_step, session)
    else:
        require(next_step is None and session is None, "Additional checks require a step.")
        result, refs, action = _task(reader, agent, name, current)
    result.update(kind=kind, id=name, memory=[])
    for key, pinned in refs.items():
        fact = read_fact(reader, key, pinned, current)
        if fact["state"] != "unchanged":
            if kind == "task" and fact["state"] == "changed_since_handoff":
                fact["state"] = "changed_since_submission"
            result["reasons"].append("memory_" + fact["state"])
        result["memory"].append(fact)
    result["reasons"] = list(dict.fromkeys(result["reasons"]))
    if result["reasons"] and result["state"] in ("ready", "done"):
        result["state"] = "verify"
    if result["state"] == "ready":
        result["next_action"] = action
    result["guidance"] = _guidance(result)
    result.update(
        _brief(result, budget, withheld_action=None if result["state"] == "ready" else action)
    )
    return result


def _recent_mail(reader, agent, selected_id):
    """Read a bounded tail of the two incoming streams without touching either cursor."""

    def candidates():
        for recipient in (agent, "_broadcast"):
            prefix = f"messages/{recipient}/"
            for key in reader.list_keys(prefix):
                leaf = key.removeprefix(prefix)
                if not key.startswith(prefix) or not is_data_leaf(leaf):
                    continue
                sender = key_sender(key, prefix)
                if recipient == "_broadcast" and sender == agent:
                    continue
                yield leaf, recipient, sender

    # Append keys begin with the sender's timestamp. Ordering across hosts is approximate.
    recent = nlargest(_MAIL_SCAN + 1, candidates())
    partial = len(recent) > _MAIL_SCAN
    messages = []
    for leaf, recipient, sender in recent[:_MAIL_SCAN]:
        if len(messages) == _MAIL_LIMIT or not reader.remaining:
            partial = True
            break
        try:
            doc = reader.get_json(f"messages/{recipient}/{leaf}")
        except _InvalidRecord:
            partial = True
            continue
        try:
            require(isinstance(doc, dict) and doc.get("to") == recipient, "Invalid recipient.")
            author = actor(doc.get("from"))
            require(sender is None or sender == author, "Invalid sender.")
            if recipient == "_broadcast" and author == agent:
                continue
            step = doc.get("step")
            if step is not None:
                require(
                    isinstance(step, str) and step.isprintable() and len(step) <= 160,
                    "Invalid step.",
                )
                step = normalize_step_id(step)
            if selected_id is not None and selected_id != step:
                continue
            sent = doc.get("sent_at")
            body = doc.get("message")
            require(
                isinstance(sent, str)
                and sent.isprintable()
                and len(sent) <= 64
                and isinstance(body, str),
                "Invalid message.",
            )
            sent = datetime.fromisoformat(sent).isoformat()
            raw = body.encode("utf-8")
        except (ValueError, click.ClickException):
            partial = True
            continue
        # Never cut off a qualification or turn a partial command into a proposal.
        if len(raw) > _MAIL_BYTES:
            partial = True
            continue
        clean, changes = redact(raw)
        messages.append(
            {
                "channel": "direct" if recipient == agent else "broadcast",
                "from": author,
                "sent_at": sent,
                "step": step,
                "message": clean.decode("utf-8"),
                "redacted": bool(changes),
            }
        )
    return messages, partial


def overview(
    store,
    cfg: dict,
    *,
    kind: str | None = None,
    id: str | None = None,
    budget: int = 768,
    next_step: str | None = None,
    session: tuple[str, str] | None = None,
) -> dict:
    """Combine directed work, checked evidence and recent mail in one read-only request."""
    require(type(budget) is int and 1 <= budget <= 65536, "Choose a budget of 1–65536 bytes.")
    require((kind is None) == (id is None), "Select both the kind and ID of the work.")
    require(
        kind == "step" or (next_step is None and session is None),
        "Additional checks require a step.",
    )
    agent = actor(_recipient(cfg))
    require(not agent.startswith("_"), "Reserved mailbox name.")
    explicit = kind is not None
    reader = _Reader(store, discovery=not explicit, reuse_events=not explicit)
    report = None
    if explicit:
        # A scoped request should work even in a very large or partially corrupt project.
        report = _inspect(reader, cfg, kind, id, budget, next_step, session)
        items = [{key: report[key] for key in ("kind", "id", "status", "owner", "next_agent")}]
        selection = "explicit"
        partial = False
    else:
        work = _discover(reader, agent)
        reader.discovery = False
        items, partial = work["items"], work["truncated"]
        if partial:
            selection = "partial"
        elif len(items) != 1:
            selection = "ambiguous" if items else "empty"
        else:
            item = items[0]
            try:
                report = _inspect(reader, cfg, item["kind"], item["id"], budget, None, None)
                selection = "single"
            except _TooManyReads:
                selection, partial = "partial", True

    mail, mail_partial = _recent_mail(reader, agent, report["id"] if explicit else None)
    if report:
        state, reasons = report["state"], report["reasons"]
        lines = report["brief"].split("\n") if report["brief"] else [state.upper()]
    else:
        state = "empty" if selection == "empty" else "select"
        reasons = [selection]
        if partial:
            lines = ["SELECT · Incomplete list. Specify --task ID or --step ID."]
        elif items:
            lines = ["SELECT · Multiple items. Specify --task ID or --step ID."]
        else:
            lines = ["EMPTY · No work directed to you."]
        lines.extend(f"{row['kind']} {_quote(row['id'])} · {row['status']}" for row in items)
    # Mail bodies are untrusted evidence in JSON only. A copied brief must not
    # reintroduce a stale instruction that was withheld from the selected work.
    lines.append(f"Recent mail · {len(mail)}" + (" shown (partial)" if mail_partial else ""))
    lines.extend(
        f"{msg['channel']} from {_quote(msg['from'])} · {_quote(msg['sent_at'])}" for msg in mail
    )
    brief = _fit_lines(lines, budget, state)
    if report:
        brief["omitted"] += report["omitted"]
    return dict(
        agent=agent,
        selection=selection,
        items=items,
        report=report,
        mail=mail,
        mail_truncated=mail_partial,
        work_truncated=partial,
        truncated=partial or mail_partial,
        state=state,
        reasons=reasons,
        **brief,
    )
