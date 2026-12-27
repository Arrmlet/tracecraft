"""Personal local import. Discovery grants no right to open a path supplied by a browser."""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

import click

from tracecraft import library, local_sources, t3code
from tracecraft.knowledge import consolidate
from tracecraft.local import Local
from tracecraft.records import fingerprint, memory_path, remember
from tracecraft.s3 import PreconditionFailed
from tracecraft.validation import require, text

PROVIDERS = {
    "claude-code": "Claude Code",
    "codex": "Codex",
    "t3code": "T3 Code",
    "hermes": "Hermes",
    "openclaw": "OpenClaw",
}
_STORAGE_ERRORS = (click.ClickException, OSError, ValueError, sqlite3.Error, RecursionError)


def personal_config(directory=None):
    require(os.name == "posix", "The personal library requires macOS or Linux.")
    parent = Path(directory).expanduser().absolute() if directory else Path.home() / ".tracecraft"
    if os.uname().sysname == "Darwin" and parent.parts[1:2] in (("var",), ("tmp",)):
        parent = Path("/private", *parent.parts[1:])
    require(
        parent.anchor == "/"
        and parent.parent != parent
        and ".." not in parent.parts
        and parent.resolve() == parent
        and str(parent).isprintable()
        and not any(
            (p / ".git").exists() or p.name == ".git"
            for p in (parent / "personal", parent, *parent.parents)
        ),
        "Choose a private, ordinary directory outside Git for the personal library.",
    )
    store = Local(parent, "personal")
    store.ensure_bucket()
    return dict(
        backend="local",
        agent_id="me",
        bucket=store.bucket,
        project=store.project,
        _library_root=store.path,
    )


def discover(name):
    require(name in PROVIDERS, "Unknown local source.")
    # A WAL checkpoint may race a read. Retry the entire metadata snapshot,
    # never a selected read, and never weaken the source identity checks.
    for delay in (0.05, 0.15, None):
        try:
            rows = t3code.discover() if name == "t3code" else local_sources.discover(name)
            break
        except local_sources.DatabaseIssue as exc:
            if delay is None or exc.reason not in ("changed", "busy"):
                raise
            time.sleep(delay)
    require(len({row.sid for row in rows}) == len(rows), "Ambiguous session IDs.")
    return sorted(rows, key=lambda row: (-(row.updated or 0), row.sid))


def _read(name, row):
    return t3code.read(row) if name == "t3code" else local_sources.read(row)


def selected_sources(name, ids):
    """CLI selection uses exact session IDs, never an ID as a filename."""
    require(ids and len(set(ids)) == len(ids), "Choose distinct session IDs.")
    rows = {r.sid: r for r in discover(name)}
    require(all(sid in rows for sid in ids), "Unknown session. Check library sources.")
    return ((name, rows[sid], _read(name, rows[sid])) for sid in ids)


def _summary(row):
    return dict(id=row.sid, group=row.group, updated=row.updated, size=row.size)


def _entry(row):
    return dict(row, check=fingerprint(row))


class Personal:
    """One local app instance. The HTTP handler serializes its requests."""

    def __init__(self, directory=None):
        self.cfg = personal_config(directory)
        self.store = Local(self.cfg["bucket"], self.cfg["project"])
        self._ticket = None
        self._choices = []
        self._following = {}

    def _follows(self, row):
        # An exact file can be forgotten and then imported again by another
        # process between polls. Consent belongs to the original selection.
        return self._following.get(row["source"]) == (row["identity"], row["generation"])

    def _home(self):
        rows = library.local_inventory(self.cfg, previews=True)
        self._following = {
            row["source"]: (row["identity"], row["generation"])
            for row in rows
            if self._follows(row)
        }
        items = [
            dict(
                source=r["source"],
                group=r["group"],
                updated=r["updated"],
                size=r["size"],
                entries=r["entries"],
                preview=r["preview"],
                following=r["source"] in self._following,
            )
            for r in rows
        ]
        facts, warnings = consolidate(self.store, overview=True)
        confirmed = [r for r in facts if r["state"] == "confirmed"]
        return dict(items=items, decisions=confirmed, warnings=warnings, providers=PROVIDERS)

    def _scan(self):
        self._ticket = secrets.token_urlsafe(24)
        self._choices.clear()
        groups = []
        existing = {r["source"]: r for r in library.local_inventory(self.cfg)}
        for name, label in PROVIDERS.items():
            group = dict(name=name, label=label, sessions=[], unavailable=False)
            groups.append(group)
            try:
                rows = discover(name)
            except _STORAGE_ERRORS as exc:
                group["unavailable"] = True
                if isinstance(exc, local_sources.DatabaseIssue):
                    group["reason"] = exc.reason
                continue
            for r in rows:
                key = f"{name}/{r.sid}"
                prior = existing.get(key)
                current = prior and prior["stamp"] == r.stamp and prior["identity"] == r.identity
                group["sessions"].append(
                    dict(
                        _summary(r),
                        choice=len(self._choices),
                        imported=bool(prior),
                        changed=bool(prior and not current),
                        messages=prior["entries"] if current else None,
                    )
                )
                self._choices.append((name, r))
        return dict(ticket=self._ticket, groups=groups)

    def _selection(self, data):
        require(
            self._ticket and data.get("ticket") == self._ticket,
            "Discovery has changed. Refresh the list and choose sessions again.",
        )
        ids = data.get("choices")
        require(
            isinstance(ids, list)
            and 1 <= len(ids) <= 25
            and all(type(i) is int and 0 <= i < len(self._choices) for i in ids)
            and len(set(ids)) == len(ids),
            "Choose up to 25 different sessions per request.",
        )
        batch = [self._choices[i] for i in ids]
        require(all(batch), "This selection has already been processed. Refresh to retry.")
        return ids, batch

    def _count(self, data):
        # Read only explicitly requested snapshots. Don't consume import choices,
        # create an index, return text or grant any ongoing refresh permission.
        ids, batch = self._selection(data)
        items = []
        for choice, (name, record) in zip(ids, batch):
            try:
                total = library.count_local_messages(name, _read(name, record))
            except _STORAGE_ERRORS:
                total = None
            items.append(dict(choice=choice, messages=total))
        return dict(items=items)

    def _import(self, data):
        follow = data.get("follow", False)
        require(type(follow) is bool, "Expected a refresh choice.")
        ids, batch = self._selection(data)
        for i in ids:
            self._choices[i] = None
        return self._apply(batch, follow)

    def _apply(self, batch, follow, *, previous=None):
        # Commit one session at a time so cancellation and corrupt neighbors are recoverable.
        result = dict(updated=0, unchanged=0, skipped=[])
        for name, record in batch:
            key = f"{name}/{record.sid}"
            try:
                expected = None
                if previous is None:
                    generation = uuid4().hex
                else:
                    generation = previous[key]["generation"]
                    expected = {key: (record.identity, previous[key]["stamp"], generation)}
                    library.check_selection(self.cfg, key, expected[key])
                data = _read(name, record)
                report = library.import_local(
                    self.cfg, [(name, record, data)], expected=expected, generation=generation
                )
            except _STORAGE_ERRORS:
                result["skipped"].append(key)
                continue
            if follow:
                self._following[key] = (record.identity, generation)
            else:
                self._following.pop(key, None)
            result["updated"] += report["updated"]
            result["unchanged"] += report["unchanged"]
        return result

    def _sync(self):
        # Refresh consent is limited to successfully imported identities in this process.
        # Never follow new sessions, even in an explicitly selected group.
        current = {}
        for name in sorted({key.partition("/")[0] for key in self._following}):
            try:
                records = discover(name)
            except _STORAGE_ERRORS:
                continue
            for record in records:
                key = f"{name}/{record.sid}"
                if key in self._following:
                    current[key] = record
        # A separate CLI or browser may revoke consent during discovery. Recheck
        # before opening any messages and again under the index write lock.
        rows = {
            r["source"]: r
            for r in library.local_inventory(self.cfg)
            if self._follows(r)
            and r["source"] in current
            and current[r["source"]].identity == r["identity"]
        }
        pending = [
            (current[key].name, current[key])
            for key, row in rows.items()
            if current[key].stamp != row["stamp"]
        ]
        stopped = sorted(self._following.keys() - rows.keys())
        for key in stopped:
            self._following.pop(key)
        result = self._apply(pending, True, previous=rows)
        for key in result["skipped"]:
            self._following.pop(key, None)
        return dict(result, stopped=stopped, following=len(self._following))

    def _save(self, data):
        ref = data["ref"]
        rows = library.lookup(self.cfg, ref)
        require(
            len(rows) == 1
            and rows[0]["kind"] == "local"
            and fingerprint(rows[0]) == data.get("check"),
            "The message changed. Review the current text before saving.",
        )
        key, value = text(data["key"], 80).strip(), text(data["value"], 1024).strip()
        require(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", key),
            "Use a key such as search.index with letters, digits, dots, dashes or underscores.",
        )
        require(not self.store.exists(memory_path(key)), "Key already in use. Choose a new key.")
        try:
            remember(
                self.store, "me", key, value, source=library.pinned_ref(rows[0]), create_only=True
            )
        except PreconditionFailed as exc:
            raise click.ClickException("Key already in use. Choose a new key.") from exc
        library.index(self.store, self.cfg)
        return {"saved": key}

    def api(self, data):
        action = data["action"]
        if action == "home":
            return self._home()
        if action == "discover":
            return self._scan()
        if action == "count":
            return self._count(data)
        if action == "import":
            return self._import(data)
        if action == "sync":
            return self._sync()
        if action == "pause":
            self._following.clear()
            return {"following": 0}
        if action == "search":
            return {"items": library.search(self.cfg, data["query"], kind="local", limit=50)}
        if action == "lookup":
            rows = library.lookup(self.cfg, data["ref"], context=2)
            require(
                rows and rows[0]["kind"] == "local",
                "The source message changed or is no longer indexed.",
            )
            return {
                "items": [
                    dict(_entry(r), match=data["ref"] in (r["ref"], library.pinned_ref(r)))
                    for r in rows
                ]
            }
        if action == "read":
            rows = library.local_entries(self.cfg, data["source"], offset=data.get("offset", 0))
            return {"items": [_entry(r) for r in rows]}
        if action == "forget":
            source = data["source"]
            name, _, sid = source.partition("/")
            require(name in PROVIDERS, "Unknown source.")
            self._following.pop(source, None)
            self._ticket = None
            return library.forget(self.cfg, name, sid)
        if action == "save":
            return self._save(data)
        if action == "export":
            # Keep the destination out of browser input, including folder names.
            folder = self.store.path / ("Notes-" + uuid4().hex[:12])
            library.index(self.store, self.cfg)
            return library.export(self.cfg, folder)
        raise ValueError("Unknown personal library action")
