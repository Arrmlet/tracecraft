"""Merge immutable observations with explicit, authoritative project decisions."""

from __future__ import annotations

import re
from collections import defaultdict

import click

from tracecraft.records import HISTORY_ROOT, fingerprint, memory_path, history_prefix
from tracecraft.s3 import PreconditionFailed

MAX_RECORDS = 256
OBS = "observations/"
_OBS_PATH = re.compile(r"observations/([\w.-]{1,96})/([0-9a-f]{64})\.json", re.ASCII)
_FIELDS = ("key", "value", "kind", "files", "source")


def _check(item):
    if (
        not isinstance(item, dict)
        or any(
            not isinstance(item.get(k), str) or not item[k].strip()
            for k in ("key", "value", "source")
        )
        or item.get("kind") not in ("decision", "constraint", "finding", "failure")
        or not isinstance(item.get("files"), list)
        or any(not isinstance(name, str) for name in item["files"])
    ):
        raise click.ClickException("Malformed memory candidate.")
    memory_path(item["key"])
    doc = {k: item[k] for k in _FIELDS}
    path = f"{OBS}{doc['key']}/{fingerprint(doc)}.json"
    if not _OBS_PATH.fullmatch(path):
        raise click.ClickException("Invalid candidate key.")
    return doc, path


def publish(store, items):
    """Immutable, retry-safe evidence. Never write the memory namespace."""
    docs = [_check(item) for item in items]
    created = 0
    for doc, path in docs:
        try:
            store.put_json(path, doc, if_none_match=True)
            created += 1
        except PreconditionFailed:
            if store.get_json(path, max_bytes=65536) != doc:
                raise click.ClickException("Existing candidate differs from its content address.")
    return {"stored": created, "duplicates": len(docs) - created}


def _from_path(path):
    if (
        not path.startswith("memory/")
        or not path.endswith(".json")
        or path.startswith(HISTORY_ROOT)
    ):
        return None
    key = path[7:-5].replace("/", ".")
    try:
        return key if memory_path(key) == path else None
    except click.ClickException:
        return None


def _load_candidates(store, paths):
    if len(paths) > MAX_RECORDS:
        raise click.ClickException("Too many observations. Review and archive older evidence.")
    observations = {}
    for path in sorted(paths):
        doc, expected = _check(store.get_json(path, max_bytes=65536))
        if path != expected:
            raise click.ClickException("Candidate content does not match its address.")
        # Preserve every distinct citation while counting one candidate per claim.
        # Keep the first source for existing readers and short context budgets.
        row = observations.setdefault((doc["kind"], doc["value"]), {**doc, "sources": []})
        if doc["source"] not in row["sources"]:
            row["sources"].append(doc["source"])
    return observations


def candidates(store, key):
    memory_path(key)
    paths = [
        path for path in store.list_keys(OBS) if (m := _OBS_PATH.fullmatch(path)) and m[1] == key
    ]
    return list(_load_candidates(store, paths).values())


def consolidate(store, *, keys=(), overview=False):
    """One effective value per exact key. Competing observations require a human decision."""
    selected = set(keys)
    for key in selected:
        memory_path(key)
    listing = store.list_keys("memory/")
    prior = {p.rpartition("/")[0] + "/" for p in listing if p.startswith(HISTORY_ROOT)}
    live = selected or {k for path in listing if (k := _from_path(path))}
    paths = defaultdict(list)
    for path in store.list_keys(OBS):
        match = _OBS_PATH.fullmatch(path)
        if match and (not selected or match[1] in selected):
            paths[match[1]].append(path)
    if not overview and max(len(live | paths.keys()), sum(map(len, paths.values()))) > MAX_RECORDS:
        raise click.ClickException("Too many memory records. Narrow the scope with --key.")
    records, warnings = [], []
    for key in sorted(live | paths.keys()):
        if overview and len(paths[key]) > MAX_RECORDS:
            # Do not choose a partial winner. Confirmed memory can still be shown.
            warnings.append({"key": key, "reason": "too_many_candidates_for_preview"})
            observations = {}
        else:
            observations = _load_candidates(store, paths[key])
        # Read live even for a candidate absent from the listing. A concurrent correction
        # must take priority over extracted evidence and every historical snapshot.
        current = store.get_json(memory_path(key), max_bytes=65536)
        if current is not None:
            if not isinstance(current, dict) or not isinstance(current.get("value"), str):
                raise click.ClickException("Malformed live memory record.")
            if any(value != current["value"] or kind == "failure" for kind, value in observations):
                warnings.append({"key": key, "reason": "overruled_by_live"})
            row = {
                k: current[k]
                for k in ("source", "version", "set_by", "revision")
                if isinstance(current.get(k), str)
            }
            records.append(dict(row, key=key, value=current["value"], state="confirmed"))
        elif history_prefix(key) in prior:
            warnings.append({"key": key, "reason": "missing_live_record"})
        elif len(observations) > 1:
            warnings.append({"key": key, "reason": "conflicting_candidates"})
        elif observations:
            records.append(dict(next(iter(observations.values())), state="candidate"))
    return records, warnings
