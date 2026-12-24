"""Deterministic project reads. No mailbox consumption, mutation or transcript access."""

from __future__ import annotations

import click

from tracecraft.protocol import normalize_step_id
from tracecraft.records import MAX_LINKS, fingerprint, memory_path, revision_check

_OUTCOMES = ("complete", "blocked", "needs_review")
_FIELDS = (
    "from_agent",
    "from_step",
    "next_agent",
    "created_at",
    "note",
    "next_action",
    "revision",
    "handoff_id",
    "state",
)


def _valid_handoff(doc, sid):
    if not isinstance(doc, dict) or not doc or doc.get("schema", 1) not in (1, 2):
        return False
    if any(doc.get(k) is not None and not isinstance(doc[k], str) for k in _FIELDS):
        return False
    if not doc.get("from_agent") or not isinstance(doc.get("from_step", sid), str):
        return False
    if "dirty" in doc and type(doc["dirty"]) is not bool:
        return False
    files = doc.get("changed_files", [])
    links = doc.get("memory_refs", {})
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        return False
    if not isinstance(links, dict) or len(links) > MAX_LINKS:
        return False
    try:
        for key, digest in links.items():
            memory_path(key)
            if not isinstance(digest, str) or len(digest) != 64:
                return False
        return normalize_step_id(doc.get("from_step", sid)) == sid
    except click.ClickException:
        return False


def read_step(store, step_id, current):
    """Reconcile independent writes. Never recommend an action from an obsolete record."""
    sid = normalize_step_id(step_id)
    prefix = f"steps/{sid}/"
    status = store.get_json(prefix + "status.json")
    claim = store.get_json(prefix + "claim.json")
    doc = store.get_json(prefix + "handoff.json")
    warnings = []
    result = {
        "step": sid,
        "status": "pending",
        "owner": None,
        "handoff": None,
        "revision_check": "unknown",
        "warnings": warnings,
    }
    if claim is not None:
        if (
            not isinstance(claim, dict)
            or not isinstance(claim.get("agent"), str)
            or not claim["agent"].strip()
        ):
            result["status"] = "unknown"
            warnings.append("invalid_claim")
            return result
        result.update(status="in_progress", owner=claim["agent"])
    if status is None:
        if claim is not None:
            warnings.append("claim_without_status")
        if doc is not None:
            warnings.append("handoff_without_status")
        elif claim is None:
            warnings.append("step_not_found")
        return result
    if (
        not isinstance(status, dict)
        or status.get("status") not in (*_OUTCOMES, "in_progress", "pending")
        or not isinstance(status.get("agent"), str)
        or not status["agent"].strip()
    ):
        result["status"] = "unknown"
        warnings.append("invalid_status")
        return result
    if claim and status["status"] == "pending":
        warnings.append("claim_conflicts_with_pending")
        return result
    result.update(status=status["status"], owner=result["owner"] or status["agent"])
    if claim and claim["agent"] != status["agent"]:
        warnings.append("status_author_differs_from_claim")
    if status["status"] not in _OUTCOMES:
        if doc is not None:
            warnings.append("unexpected_handoff")
        return result
    if isinstance(status.get("next_agent"), str):
        result["recipient"] = status["next_agent"]
    if doc is None:
        warnings.append("missing_handoff")
        return result
    if not _valid_handoff(doc, sid):
        warnings.append("invalid_handoff")
        return result
    if (
        doc.get("handoff_id") != status.get("handoff_id")
        or ("recipient" in result and doc.get("next_agent") != result["recipient"])
        or doc.get("state", "complete") != status["status"]
        or doc["from_agent"] != status["agent"]
        or (
            status.get("completed_at")
            and doc.get("created_at")
            and status["completed_at"] != doc["created_at"]
        )
    ):
        warnings.append("handoff_mismatch")
        return result
    # Whitelist fields. Never pass arbitrary bucket contents to the client.
    result["handoff"] = {
        k: doc[k] for k in (*_FIELDS, "dirty", "changed_files", "memory_refs", "schema") if k in doc
    }
    result["recipient"] = doc.get("next_agent")
    result["revision_check"] = revision_check(doc, current)
    if result["revision_check"] != "matches":
        warnings.append("revision_" + result["revision_check"])
    if not doc.get("note") and not doc.get("next_action"):
        warnings.append("empty_handoff")
    return result


def read_fact(store, key, linked_version, current):
    """Read the live value, never substitute the newest history object."""
    doc = store.get_json(memory_path(key))
    result = {"key": key, "state": "missing", "revision_check": "unknown"}
    if doc is None:
        return result
    fields = ("value", "set_by", "set_at", "revision", "version", "source")
    if (
        not isinstance(doc, dict)
        or "value" not in doc
        or any(k in doc and not isinstance(doc[k], str) for k in fields)
        or ("dirty" in doc and type(doc["dirty"]) is not bool)
    ):
        result["state"] = "invalid"
        return result
    result.update({k: doc[k] for k in fields if k in doc})
    result.update(
        state="unchanged" if fingerprint(doc) == linked_version else "changed_since_handoff",
        revision_check=revision_check(doc, current),
    )
    return result


def detailed_step(store, step_id, current):
    row = read_step(store, step_id, current)
    links = (row["handoff"] or {}).get("memory_refs", {})
    facts = [read_fact(store, key, ref, current) for key, ref in links.items()]
    row["memory"] = facts
    for fact in facts:
        if fact["state"] != "unchanged":
            row["warnings"].append(f"{fact['key']}:{fact['state']}")
    return row


def step_page(store, current, *, recipient=None, limit=20, after=None, handoffs_only=False):
    """Page over steps in key order. Bound document reads even for a sparse recipient filter."""
    prefix = "steps/"
    keys = store.list_keys(prefix, start_after=f"steps/{after}" if after else None)
    ids = sorted(
        {
            parts[1]
            for key in keys
            if len(parts := key.split("/")) == 3
            and parts[2] in ("claim.json", "status.json", "handoff.json")
            and parts[1].strip()
            and (not after or parts[1] > after)
        }
    )
    rows = []
    for sid in ids[:limit]:
        row = read_step(store, sid, current)
        doc = row["handoff"]
        if handoffs_only and not doc and row["status"] not in _OUTCOMES and not row["warnings"]:
            continue
        if recipient is not None and row.get("recipient") != recipient:
            continue
        rows.append(row)
    return {"steps": rows, "next_after": ids[limit - 1] if len(ids) > limit else None}
