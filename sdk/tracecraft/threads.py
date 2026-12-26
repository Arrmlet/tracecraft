"""Participant-scoped conversations. One immutable event per turn, ordered by slot.

Agents are routing labels, not security principals. Storage permissions are the
trust boundary. Reading a thread never follows references supplied in its text.
"""

from __future__ import annotations

import json
import re
from uuid import uuid4

import click

from tracecraft.extract import extract
from tracecraft.protocol import now_iso
from tracecraft.records import fingerprint, memory_path, remember
from tracecraft.s3 import PreconditionFailed
from tracecraft.validation import actor, require, text

MODES = ("ask", "review", "discuss")
MAX_REPLIES = 24
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
_SLOT = re.compile(r"(\d{3})(?:-[0-9a-f]{32})?\.json")
_LIMIT = 32768


def thread_id(name):
    require(isinstance(name, str) and _NAME.fullmatch(name), "Invalid thread ID.")
    return name


def _message(event):
    body = event["body"]
    require(isinstance(body, str), "Expected message text.")
    text(body.replace("\n", " "))
    refs = event["evidence"]
    require(isinstance(refs, list) and len(refs) <= 4, "Supply at most four evidence references.")
    return dict(body=body, evidence=[text(ref, 240) for ref in refs])


def _apply(row, event):
    """Replay only validated fields. The previous digest binds the whole exchange."""
    require(event["previous"] == row.get("head"), "Thread history diverged.")
    digest = fingerprint(event)
    author = actor(event["author"])
    at = text(event["created_at"], 64)
    fields = dict(author=author, created_at=at, id=digest)
    if not row:
        require(event["type"] == "start", "Missing thread opening.")
        mode, invited, budget = event["mode"], event["invited"], event["budget"]
        require(mode in MODES, "Choose ask, review or discuss.")
        require(isinstance(invited, list) and 1 <= len(invited) <= 8, "Invite 1–8 agents.")
        people = [author, *(actor(a) for a in invited)]
        require(len({p.casefold() for p in people}) == len(people), "Use distinct participants.")
        require(mode != "ask" or len(invited) == 1, "Ask exactly one agent.")
        require(mode != "review" or event["evidence"], "Include evidence for review.")
        require(type(budget) is int and 1 <= budget <= MAX_REPLIES, "Choose 1–24 replies.")
        row.update(
            id=thread_id(event["id"]),
            owner=author,
            subject=text(event["subject"], 140),
            mode=mode,
            participants=people,
            budget=budget,
            remaining=budget,
            status="open",
            created_at=at,
            messages=[dict(fields, **_message(event))],
            resolution=None,
        )
    elif event["type"] == "reply":
        require(author in row["participants"], "Not a thread participant.")
        require(row["status"] == "open", "Thread is resolved or out of replies.")
        if "provider" in event:
            require(
                event["provider"] in ("claude", "codex") and event["provider"] == author,
                "Invalid provider.",
            )
            fields["provider"] = author
            if "model" in event:
                fields["model"] = text(event["model"], 100)
        row["messages"].append(dict(fields, **_message(event)))
        row["remaining"] -= 1
        if not row["remaining"]:
            row["status"] = "exhausted"
    else:
        require(event["type"] == "resolve" and not row["resolution"], "Thread already closed.")
        require(author == row["owner"], "Only the thread owner can resolve.")
        key = text(event["key"], 96)
        memory_path(key)
        row.update(
            status="resolved", resolution=dict(fields, key=key, value=text(event["value"], 1024))
        )
    row.update(head=digest, updated_at=at)


def _read(store, name, agent, *, keys=None, listing=False):
    prefix = f"threads/{thread_id(name)}/"
    if keys is None:
        keys = store.list_keys(prefix)
    require(keys, "Thread unavailable.")
    require(len(keys) <= MAX_REPLIES + 2, "Thread exceeds the event limit.")
    row = {}
    for n, key in enumerate(sorted(keys)):
        match = _SLOT.fullmatch(key.removeprefix(prefix))
        require(
            key.startswith(prefix) and match and int(match[1]) == n,
            "Competing or missing events. Inspect the thread history.",
        )
        try:
            event = store.get_json(key, max_bytes=_LIMIT)
            require(isinstance(event, dict) and event.get("id") == name, "Invalid thread event.")
            _apply(row, event)
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise click.ClickException("Malformed or oversized thread event.") from exc
        if n == 0 and agent not in row["participants"]:
            if listing:
                return None
            raise click.ClickException("Thread unavailable.")
    return row


def iter_threads(store, agent, *, warnings=None):
    """List only conversations the configured identity participates in."""
    actor(agent)
    groups = {}
    for path in store.list_keys("threads/"):
        parts = path.split("/")
        if len(parts) == 3 and _NAME.fullmatch(parts[1]):
            groups.setdefault(parts[1], []).append(path)
    for name, keys in groups.items():
        try:
            row = _read(store, name, agent, keys=keys, listing=True)
        except click.ClickException:
            if warnings is None:
                raise
            warnings.append(
                {"key": "Threads", "reason": "A thread could not be verified and was omitted."}
            )
            continue
        if row:
            yield row


def list_threads(store, agent, *, warnings=None):
    rows = [
        {k: v for k, v in row.items() if k not in ("messages", "resolution")}
        for row in iter_threads(store, agent, warnings=warnings)
    ]
    return sorted(rows, key=lambda r: (r["updated_at"], r["id"]), reverse=True)


def _source(row):
    return f"thread:{row['id']}#{row['head']}"


def _live(store, key):
    doc = store.get_json(memory_path(key), max_bytes=65536)
    require(
        doc is None or (isinstance(doc, dict) and isinstance(doc.get("value"), str)),
        "Invalid current decision.",
    )
    return doc


def read_exchange(store, agent, name, *, allow_absent=False):
    """Read only conversation events for an MCP client or waiting responder."""
    keys = store.list_keys(f"threads/{thread_id(name)}/")
    if not keys and allow_absent:
        return None
    return _read(store, name, actor(agent), keys=keys)


def show(store, agent, thread_id):
    row = read_exchange(store, agent, thread_id)
    # Optional memory reads are never performed for agent-facing MCP or workers.
    if resolution := row["resolution"]:
        live = _live(store, resolution["key"]) or {}
        resolution["current"] = (
            live.get("source") == _source(row)
            and live.get("value") == resolution["value"]
            and live.get("version") == resolution["id"]
        )
    suggestions = []
    for msg in row["messages"]:
        for item in extract(msg["body"]):
            item["source"] = f"thread:{thread_id}#{msg['id']}"
            suggestions.append(item)
    row["suggestions"] = suggestions
    return row


def _append(store, cfg, name, row, action, **data):
    agent = actor(cfg["agent_id"])
    hf = cfg.get("backend") == "hf"
    if hf:
        require(
            store.bucket_privacy() is True, "Thread writes require a verified private HF bucket."
        )
    event = dict(
        id=thread_id(name),
        type=action,
        author=agent,
        created_at=now_iso(),
        previous=row.get("head"),
        **data,
    )
    slot = len(row.get("messages", []))
    _apply(row, event)
    require(len(json.dumps(event, indent=2).encode()) <= _LIMIT, "Thread event exceeds 32 KiB.")
    # HF slots have unique filenames. A conditional PUT alone cannot detect a
    # repeated start. Preserve the post-write check for genuine concurrent starts.
    if hf and action == "start":
        require(not store.list_keys(f"threads/{name}/"), "Thread already exists. Use a new ID.")
    suffix = "-" + uuid4().hex if hf else ""
    try:
        store.put_json(f"threads/{name}/{slot:03d}{suffix}.json", event, if_none_match=True)
    except PreconditionFailed as exc:
        raise click.ClickException("Thread changed. Read it again before writing.") from exc
    if hf:
        _read(store, name, agent)
    return row


def create(store, cfg, *, mode, subject, body, participants, budget=6, evidence=(), name=None):
    require(isinstance(participants, (tuple, list)), "Supply a list of participants.")
    return _append(
        store,
        cfg,
        uuid4().hex[:16] if name is None else name,
        {},
        "start",
        mode=mode,
        subject=subject,
        body=body,
        invited=list(participants),
        budget=budget,
        evidence=list(evidence),
    )


def _latest(store, cfg, name, head):
    row = _read(store, name, actor(cfg["agent_id"]))
    require(head == row["head"], "Thread changed. Read it again before writing.")
    return row


def reply(store, cfg, name, *, body, head, evidence=(), provider=None, model=None):
    row = _latest(store, cfg, name, head)
    attribution = {}
    if provider is not None:
        attribution["provider"] = provider
        if model is not None:
            attribution["model"] = model
    return _append(
        store, cfg, name, row, "reply", body=body, evidence=list(evidence), **attribution
    )


def resolve(store, cfg, name, *, key, value, head, replace=False, version=None):
    """Close a reviewed exchange before publishing its exact outcome as live memory."""
    row = _latest(store, cfg, name, head)
    require(row["owner"] == cfg["agent_id"], "Only the thread owner can resolve.")
    text(key, 96)
    old = _live(store, key)
    if old is not None:
        require(
            cfg.get("backend") != "hf",
            "HF cannot conditionally replace a decision. Coordinate a manual memory set or use a new key.",
        )
        require(
            replace is True
            and isinstance(version, str)
            and bool(version)
            and version == old.get("version"),
            "Decision exists or changed. Verify its current version before replacing.",
        )
    else:
        require(not replace and version is None, "Decision is missing. Check the key first.")
    row = _append(store, cfg, name, row, "resolve", key=key, value=value)
    # Stores do not provide a transaction over the thread and memory objects.
    # Never replay an old resolution when reading or after a competing edit.
    try:
        if _live(store, key) != old:
            raise ValueError("Competing decision")
        remember(
            store,
            cfg["agent_id"],
            key,
            value,
            source=_source(row),
            version=row["head"],
            create_only=old is None,
            expected=old,
        )
        result = show(store, cfg["agent_id"], name)
        if not result["resolution"]["current"]:
            raise ValueError("Live decision changed")
        return result
    except Exception as exc:
        raise click.ClickException(
            "Thread closed. Could not verify live memory. Check memory get and history before a manual correction."
        ) from exc
