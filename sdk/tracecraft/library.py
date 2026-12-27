"""An explicitly refreshed, offline search index. It is never a source of live decisions."""

from __future__ import annotations

import hashlib
import heapq
import io
import json
import math
import os
import re
import sqlite3
import stat
import unicodedata
from collections import defaultdict
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

import click

from tracecraft.extract import extract
from tracecraft.harness import REGISTRY, HermesHarness, get_harness
from tracecraft.knowledge import _from_path
from tracecraft.local_sources import source_root
from tracecraft.mirror import (
    PART_RE,
    _check_claude_project,
    _lines,
    committed_parts,
    endpoint,
    session_prefix,
)
from tracecraft.records import fingerprint
from tracecraft.redact import redact
from tracecraft.replay import printable

KINDS = ("decision", "thread", "session", "local")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    kind TEXT, source TEXT, digest TEXT, PRIMARY KEY(kind, source)
);
CREATE TABLE IF NOT EXISTS local_imports (
    source TEXT PRIMARY KEY, label TEXT, updated REAL, size INTEGER, stamp TEXT, identity TEXT,
    generation TEXT
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY, kind TEXT, source TEXT, ref TEXT UNIQUE,
    author TEXT, created_at TEXT, body TEXT, evidence TEXT
);
CREATE INDEX IF NOT EXISTS by_source ON entries(kind, source, id);
CREATE VIRTUAL TABLE IF NOT EXISTS hits USING fts5(
    body, source, author, content='entries', content_rowid='id'
);
CREATE VIRTUAL TABLE IF NOT EXISTS vocabulary USING fts5vocab(hits, 'row');
CREATE TRIGGER IF NOT EXISTS on_insert AFTER INSERT ON entries BEGIN
    INSERT INTO hits(rowid, body, source, author)
    VALUES (new.id, new.body, new.source, new.author);
END;
CREATE TRIGGER IF NOT EXISTS on_delete AFTER DELETE ON entries BEGIN
    INSERT INTO hits(hits, rowid, body, source, author)
    VALUES ('delete', old.id, old.body, old.source, old.author);
END;
"""


def index_path(cfg):
    """A different index per destination and agent. Never persist credentials."""
    # Only a caller in this process can supply a Path. Never follow a value
    # supplied by a JSON project config or browser request.
    if isinstance(root := cfg.get("_library_root"), Path):
        return root / "library.sqlite3"
    scope = {
        "backend": cfg.get("backend", "s3"),
        "endpoint": endpoint(cfg),
        "bucket": cfg["bucket"],
        "project": cfg["project"],
        "agent": cfg["agent_id"],
    }
    demo = cfg.get("_demo_dir")
    home = demo if isinstance(demo, Path) else Path.home()
    return home / ".tracecraft" / "library" / f"{fingerprint(scope)}.sqlite3"


def _private(path):
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
        or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077))
    ):
        raise click.ClickException("Expected a private, user-owned library without links.")


@contextmanager
def _open(cfg, *, write=False):
    path = index_path(cfg)
    try:
        if not write and not path.exists():
            yield None
            return
        if write:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private(path.parent)
        if write and not path.exists():
            path.touch(mode=0o600, exist_ok=False)
        _private(path)
        if not path.is_file():
            raise click.ClickException("Invalid library database.")
        uri = path.as_uri() + ("?mode=rw" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA temp_store = MEMORY")
            if write:
                db.executescript(_SCHEMA)
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
    except (OSError, sqlite3.Error) as exc:
        raise click.ClickException(f"Library operation failed: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise click.ClickException("Invalid, unreadable or oversized library input.") from exc


def _clean(text):
    return printable(redact(str(text or "").encode("utf8", "replace"))[0].decode())


_CODEX_WRAPPER = re.compile(
    r"<(environment_context|skill|subagent_notification|recommended_plugins|goal_context)>"
    r".*</\1>|"
    r'<codex_internal_context source="[a-z0-9_.-]+">.*</codex_internal_context>|'
    r"# AGENTS\.md instructions(?: for [^\n]+)?\s+<INSTRUCTIONS>.*</INSTRUCTIONS>",
    re.IGNORECASE | re.DOTALL,
)


def _message(row, *, codex=False):
    """Accept speaker text, never tool results, system instructions or reasoning blocks."""
    if not isinstance(row, dict) or row.get("isMeta") or "toolUseResult" in row:
        return
    event = row.get("payload", row.get("message", row))
    if (
        not isinstance(event, dict)
        or row.get("channel") == "analysis"
        or event.get("channel") == "analysis"
    ):
        return
    if row.get("type") == "event_msg":
        if not isinstance(event.get("type"), str):
            return
        role = {"user_message": "user", "agent_message": "assistant"}.get(event.get("type"))
        body = event.get("message")
    else:
        role = event.get("role")
        body = event.get("content")
    if role not in ("user", "assistant"):
        return
    # Codex can emit runtime context as separate input_text parts with role=user.
    # Match only complete known wrappers. Leave quoted examples, true user events
    # and ordinary prompts in the same message intact.
    filter_context = codex and role == "user" and row.get("type") == "response_item"
    if isinstance(body, list):
        body = "\n".join(
            part["text"]
            for part in body
            if isinstance(part, dict)
            and part.get("type") in ("text", "input_text", "output_text")
            and isinstance(part.get("text"), str)
            and not (filter_context and _CODEX_WRAPPER.fullmatch(part["text"].strip()))
        )
    elif filter_context and isinstance(body, str) and _CODEX_WRAPPER.fullmatch(body.strip()):
        return
    if isinstance(body, str) and body.strip():
        return role, body


def _transcript(lines, *, strict=False, codex=False, allow_empty=False):
    previous = None
    found = False
    for line_no, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError) as exc:
            if strict and line.strip():
                raise click.ClickException("Invalid or incomplete local transcript.") from exc
            continue
        if strict and not isinstance(row, dict):
            raise click.ClickException("Invalid or incomplete local transcript.")
        if not (message := _message(row, codex=codex)):
            continue
        # Codex can record a single turn as both an event and a response item.
        envelope = row.get("type")
        if (
            previous
            and previous[0] == message
            and (
                (previous[1], envelope)
                in (("event_msg", "response_item"), ("response_item", "event_msg"))
            )
        ):
            previous = None
            continue
        previous = message, envelope
        author, body = message
        found = True
        timestamp = row.get("timestamp")
        if not isinstance(timestamp, (str, int, float)):
            timestamp = None
        yield f"L{line_no}", author, timestamp, body, []
    if strict and not found and not allow_empty:
        raise click.ClickException("No user or assistant text in this session.")


def count_local_messages(name, data):
    """Count the same visible turns as import, distinguishing zero from malformed input."""
    rows = _transcript(io.BytesIO(data), strict=True, codex=name == "codex", allow_empty=True)
    return sum(1 for _ in rows)


def _discussion(thread):
    yield "subject", thread["owner"], thread["created_at"], thread["subject"], []
    for item in thread["messages"]:
        yield item["id"], item["author"], item["created_at"], item["body"], item.get("evidence", [])
    if result := thread.get("resolution"):
        yield (
            result["id"],
            result["author"],
            result["created_at"],
            f"Thread resolution · {result['key']} = {result['value']}",
            [f"decision:{result['key']}#{result['id']}"],
        )


def _project(store, agent):
    from tracecraft.threads import iter_threads

    for key in store.list_keys("memory/"):
        if not (name := _from_path(key)):
            continue
        doc = store.get_json(key, max_bytes=65536)
        if not isinstance(doc, dict) or not isinstance(doc.get("value"), str):
            raise click.ClickException("Missing or invalid live decision. Retry the refresh.")
        version = doc.get("version")
        if not isinstance(version, str) or not version.isprintable() or not version:
            version = fingerprint(doc)
        evidence = [doc["source"]] if doc.get("source") else []
        row = (version, doc.get("set_by"), doc.get("set_at"), doc["value"], evidence)
        yield "decision", name, fingerprint(doc), [row], None

    for thread in iter_threads(store, agent):
        yield "thread", thread["id"], thread["head"], _discussion(thread), None

    # One listing for every recording. Only download committed data in changed sessions.
    manifests = []
    parts = defaultdict(dict)
    for key in store.list_keys("sessions/"):
        prefix, _, leaf = key.rpartition("/")
        if len(prefix.split("/")) != 3:
            continue
        if leaf == "meta.json":
            manifests.append(prefix + "/")
        elif match := PART_RE.fullmatch(leaf):
            parts[prefix + "/"][key] = int(match[1])
    for prefix in manifests:
        _, name, sid, _ = prefix.split("/")
        session_prefix(name, sid)
        doc = store.get_json(prefix + "meta.json", max_bytes=16 * 1024 * 1024)
        if not isinstance(doc, dict) or doc.get("harness") != name or doc.get("session_id") != sid:
            raise click.ClickException("Missing or inconsistent session metadata.")
        keys = committed_parts(doc, prefix, parts[prefix])
        rows = _transcript(_lines(store, doc, keys))
        yield "session", f"{name}/{sid}", fingerprint(doc), rows, None


def check_selection(cfg, source, expected):
    """Recheck each pending refresh just before opening its transcript."""
    with _open(cfg) as db:
        row = (
            db is not None
            and db.execute(
                "SELECT identity, stamp, generation FROM local_imports WHERE source=?", (source,)
            ).fetchone()
        )
        if not row or tuple(row) != expected:
            raise click.ClickException("Local selection changed. Choose the session again.")


def _update(cfg, sources, *, refresh, expected=None):
    """Replace sources atomically. A failed download rolls back the refresh."""
    updated = unchanged = 0
    with _open(cfg, write=True) as db:
        prior = {}
        if refresh:
            prior = {
                (row["kind"], row["source"]): row["digest"]
                for row in db.execute("SELECT * FROM sources WHERE kind != 'local'")
            }
        elif "generation" not in {
            r["name"] for r in db.execute("PRAGMA table_info(local_imports)")
        }:
            # Earlier previews did not distinguish two imports of the same snapshot.
            # Migrate under the write lock. Existing sessions remain unfollowed.
            db.execute("ALTER TABLE local_imports ADD COLUMN generation TEXT")
        for kind, source, digest, rows, details in sources:
            if refresh:
                old = prior.pop((kind, source), None)
            else:
                # A single local import should not enumerate every previous session.
                previous = db.execute(
                    "SELECT digest, identity, stamp, generation FROM sources "
                    "LEFT JOIN local_imports USING(source) "
                    "WHERE kind='local' AND source=?",
                    (source,),
                ).fetchone()
                if expected is not None and (
                    not previous
                    or not previous["identity"]
                    or not previous["generation"]
                    or expected.get(source)
                    != (previous["identity"], previous["stamp"], previous["generation"])
                    or details["identity"] != previous["identity"]
                ):
                    raise click.ClickException("Local selection changed. Choose the session again.")
                old = previous["digest"] if previous else None
                if details is None:
                    db.execute("DELETE FROM local_imports WHERE source=?", (source,))
                else:
                    if expected is not None:
                        details["generation"] = previous["generation"]
                    db.execute(
                        "INSERT OR REPLACE INTO local_imports "
                        "(source, label, updated, size, stamp, identity, generation) "
                        "VALUES (:source, :label, :updated, :size, :stamp, :identity, :generation)",
                        dict(source=source, **details),
                    )
            if old == digest:
                unchanged += 1
                continue
            db.execute("DELETE FROM entries WHERE kind=? AND source=?", (kind, source))
            db.execute("INSERT OR REPLACE INTO sources VALUES (?, ?, ?)", (kind, source, digest))
            for suffix, author, created_at, body, evidence in rows:
                db.execute(
                    "INSERT INTO entries VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        kind,
                        source,
                        f"{kind}:{source}#{suffix}",
                        _clean(author),
                        _clean(created_at),
                        _clean(body),
                        json.dumps([_clean(e) for e in evidence]),
                    ),
                )
            updated += 1
        if refresh:
            for table in ("entries", "sources"):
                db.executemany(f"DELETE FROM {table} WHERE kind=? AND source=?", prior)
        count = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        return {
            "updated": updated,
            "unchanged": unchanged,
            "removed": len(prior) if refresh else 0,
            "entries": count,
        }


def index(store, cfg):
    """Refresh the project snapshot without touching separately imported local histories."""
    return _update(cfg, _project(store, cfg["agent_id"]), refresh=True)


def import_sessions(cfg, name, *, session_ids=(), cwd=None, all_sessions=False):
    """Import selected local text into SQLite. This function never opens a storage backend."""
    if bool(session_ids) == all_sessions or (all_sessions and name != "claude-code"):
        raise click.ClickException("Select exact --session-id values or use --all for Claude Code.")
    # Keep project-mode Claude cwd checks and bulk selection, while honoring
    # the same profile as 'library sources' for all file-backed providers.
    if os.name == "posix" and name in ("claude-code", "codex", "openclaw"):
        harness = REGISTRY[name](root=source_root(name))
    else:
        harness = get_harness(name)
    discovered = harness.discover((cwd or Path.cwd()).expanduser().resolve())
    chosen = {}
    for session in discovered:
        sid = session.session_id
        if not all_sessions and sid not in session_ids:
            continue
        session_prefix(name, sid)
        if sid in chosen:
            raise click.ClickException("Ambiguous local session ID.")
        if session.path.is_symlink() or not session.path.is_file():
            raise click.ClickException("Only regular, non-symlink files can be imported.")
        chosen[sid] = session
    if not chosen or set(session_ids) - chosen.keys():
        command = "library sources" if os.name == "posix" else "session local"
        raise click.ClickException(
            f"Session not found. Check IDs with 'tracecraft {command} --harness {name}'."
        )

    def selected():
        for sid, session in chosen.items():
            if isinstance(harness, HermesHarness):
                data, _ = harness.read_new(session, 0, require_session=True)
            else:
                data, _ = harness.read_new(session, 0)
            if name == "claude-code":
                _check_claude_project(session, data)
            yield (
                "local",
                f"{name}/{sid}",
                ("codex2:" if name == "codex" else "") + hashlib.sha256(data).hexdigest(),
                _transcript(io.BytesIO(data), codex=name == "codex"),
                None,
            )

    return _update(cfg, selected(), refresh=False)


def _local_details(record):
    """Keep only display metadata and opaque refresh checks. Never persist the adapter path."""
    group, updated, size = record.group, record.updated, record.size
    stamp, identity = record.stamp, getattr(record, "identity", None)
    if (
        not isinstance(group, str)
        or not group.isprintable()
        or "/" in group
        or "\\" in group
        or (
            updated is not None
            and (type(updated) not in (float, int) or not math.isfinite(updated))
        )
        or (size is not None and (type(size) is not int or not 0 <= size < 2**63))
        or any(
            not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,256}", value)
            for value in (stamp, identity)
            if value is not None
        )
        or stamp is None
    ):
        raise click.ClickException("Invalid local session metadata.")
    return dict(label=_clean(group), updated=updated, size=size, stamp=stamp, identity=identity)


def import_local(cfg, sources, *, expected=None, generation=None):
    """Atomically index selected (harness, discovery record, JSONL bytes) snapshots.

    A manual import starts a new generation, even when its snapshot is unchanged.
    Refresh with {source: (identity, stamp, generation)} from local_inventory.
    Compare all three under the write lock in case a source was removed and reselected.
    """

    def selected():
        seen = set()
        for name, record, data in sources:
            session_prefix(name, record.sid)
            source = f"{name}/{record.sid}"
            if source in seen:
                raise click.ClickException("Ambiguous local session ID.")
            seen.add(source)
            if not isinstance(data, bytes) or not data:
                raise click.ClickException("Empty or unreadable local transcript.")
            # Only reuse digests computed after strict parsing. Legacy imports
            # can include empty sessions and skip incomplete records.
            prefix = "checked:codex2:" if name == "codex" else "checked:"
            digest = prefix + hashlib.sha256(data).hexdigest()
            rows = _transcript(io.BytesIO(data), strict=True, codex=name == "codex")
            details = _local_details(record)
            details["generation"] = generation or uuid4().hex
            yield "local", source, digest, rows, details
        if not seen:
            raise click.ClickException("Select at least one local session.")

    return _update(cfg, selected(), refresh=False, expected=expected)


def local_inventory(cfg, *, previews=False):
    """List only imported sessions. Older libraries are readable without schema writes."""
    with _open(cfg) as db:
        if db is None:
            return []
        columns = {r["name"] for r in db.execute("PRAGMA table_info(local_imports)")}
        generation = "d.generation" if "generation" in columns else "NULL"
        if columns:
            details = "local_imports"
        else:
            details = "(SELECT NULL source, NULL label, NULL updated, NULL size, NULL stamp, NULL identity)"
        # Only the post-import library view needs message excerpts. Discovery and
        # refresh must be able to compare metadata without fetching any text.
        preview = ""
        if previews:
            preview = """, (SELECT substr(e.body, 1, 96) FROM entries e
                        WHERE e.kind='local' AND e.source=s.source
                        ORDER BY e.id LIMIT 1) AS preview"""
        rows = db.execute(f"""
            SELECT s.source, COALESCE(d.label, '') AS "group", d.updated, d.size, d.stamp, d.identity,
                   {generation} AS generation,
                   (SELECT COUNT(*) FROM entries e
                    WHERE e.kind='local' AND e.source=s.source) AS entries
                   {preview}
            FROM sources s LEFT JOIN {details} d ON d.source=s.source
            WHERE s.kind='local' ORDER BY d.updated DESC, s.source
        """)
        return [dict(row) for row in rows]


def local_entries(cfg, source, offset=0, limit=50):
    """Read a bounded page in original transcript order from the private index only."""
    if (
        not isinstance(source, str)
        or type(offset) is not int
        or not 0 <= offset < 2**63
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise click.ClickException("Choose a local source, nonnegative offset and limit of 1–100.")
    with _open(cfg) as db:
        if db is None:
            return []
        rows = db.execute(
            "SELECT * FROM entries WHERE kind='local' AND source=? ORDER BY id LIMIT ? OFFSET ?",
            (source, limit, offset),
        )
        return [_entry(row) for row in rows]


def forget(cfg, name, session_id):
    """Remove a local snapshot only. No write to its original transcript or a shared store."""
    session_prefix(name, session_id)
    source = f"{name}/{session_id}"
    with _open(cfg, write=True) as db:
        if not db.execute(
            "DELETE FROM sources WHERE kind='local' AND source=?", (source,)
        ).rowcount:
            raise click.ClickException("Local import not found.")
        db.execute("DELETE FROM entries WHERE kind='local' AND source=?", (source,))
        db.execute("DELETE FROM local_imports WHERE source=?", (source,))
    return {"removed": source}


def _expand(db, terms, vectors):
    """Take two streaming passes to bound memory even on large embedding files."""
    dimensions = None

    def rows(stream, wanted):
        nonlocal dimensions
        for number, line in enumerate(stream, 1):
            parts = line.split(maxsplit=1)
            if not parts:
                continue
            if number == 1 and len(parts) == 2 and all(s.strip().isdigit() for s in parts):
                dimensions = int(parts[1])
                continue
            name = parts[0].casefold()
            if name not in wanted:
                continue
            try:
                vector = tuple(map(float, parts[1].split()))
            except (ValueError, IndexError):
                raise click.ClickException(f"Invalid embedding on line {number}.") from None
            if dimensions is None:
                dimensions = len(vector)
            norm = math.hypot(*vector)
            if not norm or not math.isfinite(norm) or dimensions != len(vector):
                raise click.ClickException(f"Invalid embedding on line {number}.")
            yield name, tuple(x / norm for x in vector)

    with Path(vectors).open(encoding="utf-8") as stream:
        queries = dict(rows(stream, set(terms)))
        if not queries:
            return []
        stream.seek(0)
        vocab = {row[0] for row in db.execute("SELECT term FROM vocabulary")} - set(terms)
        scores = (
            (max(sum(x * y for x, y in zip(v, q)) for q in queries.values()), word)
            for word, v in rows(stream, vocab)
        )
        return [word for score, word in heapq.nlargest(8, scores) if score >= 0.70]


def _entry(row):
    data = dict(row)
    del data["id"]
    data["evidence"] = json.loads(data["evidence"])
    return data


def _matches(db, terms, kind, limit):
    # Only quoted tokens, no FTS syntax or arbitrary column filters from the query.
    expression = " OR ".join('"' + term + '"' for term in terms)
    return db.execute(
        """
        SELECT e.id, e.kind, e.source, e.ref, e.author, e.created_at, e.evidence,
               snippet(hits, 0, '', '', '…', 48) AS body
        FROM hits JOIN entries e ON hits.rowid = e.id
        WHERE hits MATCH ? AND (? IS NULL OR e.kind = ?)
        ORDER BY bm25(hits), e.id LIMIT ?
        """,
        (expression, kind, kind, limit),
    )


def _query_words(query):
    # Keep marks attached to the preceding letter. Splitting at a combining
    # accent turns one word into two unrelated OR terms. Leave normalization
    # to FTS5 so the query and the indexed text receive identical treatment.
    start = None
    for i, char in enumerate(query):
        if char.isalnum():
            if start is None:
                start = i
        elif start is not None and not unicodedata.category(char).startswith("M"):
            yield query[start:i]
            start = None
    if start is not None:
        yield query[start:]


def search(cfg, query, *, limit=10, kind=None, vectors=None):
    """Search offline with BM25 and optional reciprocal rank fusion over semantic neighbors."""
    if not 1 <= limit <= 100 or kind not in (None, *KINDS):
        raise click.ClickException("Invalid search kind or limit.")
    terms = list(dict.fromkeys(_query_words(query))) if len(query) <= 1024 else []
    if not terms or len(terms) > 32:
        raise click.ClickException("Use 1–32 search words and at most 1024 characters.")
    with _open(cfg) as db:
        if db is None:
            return []
        neighbors = _expand(db, {word.casefold() for word in terms}, vectors) if vectors else []
        scores = defaultdict(float)
        results = {}
        for words, weight in ((terms, 1.0), (neighbors, 0.75)):
            if words:
                for rank, row in enumerate(_matches(db, words, kind, limit * 2), 1):
                    scores[row["id"]] += weight / (60 + rank)
                    results.setdefault(row["id"], row)
        best = sorted(scores, key=scores.get, reverse=True)[:limit]
        return [_entry(results[rowid]) for rowid in best]


def pinned_ref(entry):
    """Tie a saved decision to the indexed message the user actually reviewed."""
    return f"{entry['ref']}@{fingerprint(entry)}"


def _resolve(db, ref):
    # Ordinary search references and legacy decisions are still line-based.
    # Verify saved citations inside the same snapshot as the read or export.
    pin = re.fullmatch(r"(local:.+#L[0-9]+)@[0-9a-f]{64}", ref)
    row = db.execute("SELECT * FROM entries WHERE ref=?", (pin[1] if pin else ref,)).fetchone()
    if pin and row and pinned_ref(_entry(row)) != ref:
        return None
    return row


def lookup(cfg, ref, *, context=0):
    """Resolve an exact citation and adjacent messages from the same source only."""
    if not 0 <= context <= 20:
        raise click.ClickException("Use 0–20 context entries.")
    with _open(cfg) as db:
        if db is None:
            return []
        row = _resolve(db, ref)
        if not row:
            return []
        # A source is always reinserted together with no intervening writes.
        rows = db.execute(
            "SELECT * FROM entries WHERE kind=? AND source=? AND id BETWEEN ? AND ? ORDER BY id",
            (row["kind"], row["source"], row["id"] - context, row["id"] + context),
        )
        return [_entry(item) for item in rows]


def suggest(cfg, ref, *, context=0):
    """Preview possible memories, retaining disagreements and each exact source citation."""
    rows = lookup(cfg, ref, context=context)
    if not rows:
        raise click.ClickException("Reference not found in this library.")
    items = []
    for row in rows:
        try:
            candidates = extract(row["body"])
        except ValueError as exc:
            raise click.ClickException("Too many candidates in one entry.") from exc
        if len(items) + len(candidates) > 256:
            raise click.ClickException("Too many candidates. Narrow the context.")
        items.extend(dict(item, source=row["ref"]) for item in candidates)
    return {"mode": "preview", "items": items}


def _fence(value):
    """Use a fence longer than any literal run, including embedded Markdown and HTML."""
    fence = "~" * max(3, 1 + max((len(run) for run in re.findall(r"~+", value)), default=0))
    return f"{fence}text\n{value}\n{fence}\n\n"


def export(cfg, destination):
    """Write one inert Markdown note per source, with links only to generated filenames."""
    root = Path(destination)
    with _open(cfg) as db:
        if db is None:
            raise click.ClickException("Run 'tracecraft library index' or import a session first.")
        rows = db.execute("SELECT kind, source FROM sources ORDER BY kind, source")
        names = {
            (row["kind"], row["source"]): f"{row['kind']}-{fingerprint(dict(row))[:24]}.md"
            for row in rows
        }
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        with (root / "Index.md").open("x", encoding="utf8") as toc:
            toc.write("# Tracecraft\n\n")
            for (kind, source), name in names.items():
                label = re.sub(r"[^\w .:/-]", "_", source)
                toc.write(f"- [{kind} · {label}]({name})\n")
                with (root / name).open("x", encoding="utf8") as note:
                    note.write(f"# {kind} · {label}\n\n[Index](Index.md)\n\n")
                    rows = db.execute(
                        "SELECT * FROM entries WHERE kind=? AND source=? ORDER BY id",
                        (kind, source),
                    )
                    for n, row in enumerate(rows, 1):
                        item = _entry(row)
                        note.write(f"## {n}\n\n")
                        note.write(
                            _fence(
                                f"{item['author']} · {item['created_at']}\n{item['ref']}\n\n{item['body']}"
                            )
                        )
                        for ref in item["evidence"]:
                            note.write(_fence(ref))
                            link = _resolve(db, ref)
                            if link:
                                target = names[link["kind"], link["source"]]
                                note.write(f"[Open evidence]({target})\n\n")
                            elif ref.startswith("local:"):
                                note.write("Source message changed or is no longer indexed.\n\n")
        return {"notes": len(names), "index": str(root / "Index.md")}
