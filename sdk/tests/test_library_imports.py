"""Private imported session browsing. All transcripts and metadata are synthetic."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import click
import pytest

from tracecraft import library
from tracecraft.records import remember
from tracecraft.store import store_from_config


@pytest.fixture
def cfg(tmp_path):
    return dict(
        backend="local",
        bucket=str(tmp_path / "data"),
        project="sample",
        agent_id="user",
        _library_root=tmp_path / "private",
    )


def record(sid, **changes):
    fields = dict(
        sid=sid,
        group="sample",
        updated=123.0,
        size=None,
        stamp="a" * 64,
        identity="b" * 64,
        path=Path("/sensitive/never-save-this"),
    )
    return SimpleNamespace(**(fields | changes))


def lines(*rows):
    return b"\n".join(json.dumps(row).encode() for row in rows)


TEXT = lines(dict(role="assistant", content="Original answer"))


def test_selected_snapshots_are_searchable_and_private(cfg):
    token = "AKIA" + "X" * 16
    body = lines(
        dict(role="user", content=f"question {token}"),
        dict(role="system", content="excluded"),
        dict(role="tool", content="excluded"),
        dict(role="assistant", channel="analysis", content="excluded"),
        dict(role="assistant", content="visible answer"),
    )
    path = library.index_path(cfg)
    assert path == cfg["_library_root"] / "library.sqlite3"
    assert library.local_inventory(cfg) == []
    assert library.local_entries(cfg, "codex/first") == []
    assert not path.exists()
    assert library.import_local(
        cfg,
        [
            ("codex", record("first", size=len(body), group=token), body),
            ("t3code", record("second", updated=456), TEXT),
            ("hermes", record("third", updated=None), TEXT),
        ],
    ) == dict(updated=3, unchanged=0, removed=0, entries=4)
    second, first, third = library.local_inventory(cfg)
    assert len({row["generation"] for row in (first, second, third)}) == 3
    assert first.pop("generation")
    assert second["source"] == "t3code/second" and second["entries"] == 1
    assert third["source"] == "hermes/third" and third["updated"] is None
    assert first == dict(
        source="codex/first",
        group="[REDACTED:aws_access_key]",
        updated=123,
        size=len(body),
        stamp="a" * 64,
        identity="b" * 64,
        entries=2,
    )
    rows = library.local_entries(cfg, first["source"])
    assert [r["ref"] for r in rows] == ["local:codex/first#L1", "local:codex/first#L5"]
    assert library.local_entries(cfg, first["source"], offset=1, limit=1) == rows[1:]
    assert library.local_entries(cfg, first["source"], offset=2) == []
    assert library.lookup(cfg, rows[-1]["ref"], context=1) == rows
    assert library.search(cfg, "visible") == [rows[-1]]
    assert not Path(cfg["bucket"]).exists()
    raw = path.read_bytes()
    for item in (b"excluded", token.encode(), b"never-save-this"):
        assert item not in raw
    # A JSON config cannot redirect storage into the personal index.
    untrusted = dict(cfg, _library_root=str(cfg["_library_root"]))
    assert library.index_path(untrusted) != path
    assert not library.local_inventory(untrusted)


def test_metadata_follows_refresh_and_removal_without_crossing_project_records(cfg):
    record1 = record("same")
    library.import_local(cfg, [("codex", record1, TEXT)])
    updated = record("same", stamp="c" * 64, updated=900, size=22)
    result = library.import_local(cfg, [("codex", updated, TEXT)])
    assert result["unchanged"] == 1 and result["updated"] == 0
    (item,) = library.local_inventory(cfg)
    assert (item["updated"], item["size"], item["stamp"]) == (900, 22, updated.stamp)
    store = store_from_config(cfg)
    remember(store, "dev", "decision", "Visible only in project search")
    library.index(store, cfg)
    assert library.local_inventory(cfg) == [item]
    assert library.local_entries(cfg, "decision") == []
    assert library.local_entries(cfg, "' OR 1=1 --") == []
    changed = lines(dict(role="user", content="Replacement"))
    library.import_local(cfg, [("codex", record1, changed)])
    assert library.search(cfg, "Replacement") and not library.search(cfg, "Original")
    library.forget(cfg, "codex", "same")
    assert not library.local_inventory(cfg)
    assert not library.search(cfg, "Replacement") and library.search(cfg, "Visible")
    with closing(sqlite3.connect(library.index_path(cfg))) as db:
        assert not db.execute("SELECT * FROM local_imports").fetchall()


def test_codex_import_excludes_runtime_parts_without_discarding_prompts(cfg):
    def parts(*texts):
        body = [dict(type="input_text", text=t) for t in texts]
        return dict(type="response_item", payload=dict(role="user", content=body))

    raw = lines(
        parts("# AGENTS.md instructions for /work\n\n<INSTRUCTIONS>\ninternal\n</INSTRUCTIONS>"),
        parts("<environment_context>\n<cwd>internal</cwd>\n</environment_context>"),
        parts(
            '<codex_internal_context source="extension">internal</codex_internal_context>',
            "<skill>internal</skill>",
            "Please review the parser",
        ),
        dict(
            type="event_msg", payload=dict(type="user_message", message="Please review the parser")
        ),
        parts("Explain <skill>example</skill>"),
        parts("<project_context>custom</project_context>"),
        dict(type="event_msg", payload=dict(type="user_message", message="<skill>literal</skill>")),
    )
    library.import_local(cfg, [("codex", record("mixed"), raw)])
    (item,) = library.local_inventory(cfg, previews=True)
    assert item["preview"] == "Please review the parser"
    assert not library.search(cfg, "internal")
    rows = library.local_entries(cfg, item["source"])
    assert [row["body"] for row in rows] == [
        "Please review the parser",
        "Explain <skill>example</skill>",
        "<project_context>custom</project_context>",
        "<skill>literal</skill>",
    ]
    assert rows[0]["ref"] == "local:codex/mixed#L3"


def test_codex_duplicate_at_end_is_one_visible_message(cfg):
    raw = lines(
        dict(type="event_msg", payload=dict(type=[], message="excluded")),
        dict(
            type="response_item",
            channel="analysis",
            payload=dict(role="assistant", content="excluded"),
        ),
        dict(
            type="event_msg",
            payload=dict(type="user_message", message="A question"),
            timestamp={"hidden": "excluded"},
        ),
        dict(type="response_item", payload=dict(role="user", content="A question")),
    )
    assert library.import_local(cfg, [("codex", record("abc"), raw)])["entries"] == 1
    (row,) = library.local_entries(cfg, "codex/abc")
    assert row["body"] == "A question" and row["ref"] == "local:codex/abc#L3"
    assert b"excluded" not in library.index_path(cfg).read_bytes()


@pytest.mark.skipif(os.name != "posix", reason="Uses POSIX hard links")
def test_import_never_initializes_another_database_via_hard_link(cfg):
    original = Path.home() / "state.db"
    with closing(sqlite3.connect(original)) as db:
        db.execute("CREATE TABLE personal_notes (id INTEGER PRIMARY KEY)")
    original.chmod(0o600)
    before = original.read_bytes()
    link = library.index_path(cfg)
    link.parent.mkdir(mode=0o700)
    link.hardlink_to(original)
    with pytest.raises(click.ClickException, match="links"):
        library.import_local(cfg, [("hermes", record("id"), TEXT)])
    assert original.read_bytes() == before


@pytest.mark.parametrize(
    "broken",
    [b"", b"\n", b'{"role":"tool","content":"no"}', TEXT + b'\n{"role":"assistant"'],
)
def test_bad_source_rolls_back_entire_batch(cfg, broken):
    library.import_local(cfg, [("codex", record("prior"), TEXT)])
    original = library.local_inventory(cfg)
    with pytest.raises(click.ClickException):
        library.import_local(
            cfg,
            [
                ("hermes", record("other"), TEXT),
                ("codex", record("prior", updated=900), broken),
            ],
        )
    assert library.local_inventory(cfg) == original
    assert len(library.search(cfg, "Original")) == 1


def test_legacy_imports_are_readable_without_mutation_and_drop_outdated_metadata(cfg):
    path = Path.home() / ".codex/sessions/2026/01/01/rollout-2026-01-01T01-01-01-id.jsonl"
    path.parent.mkdir(parents=True)
    path.write_bytes(TEXT)
    library.import_sessions(cfg, "codex", session_ids=["id"])
    db_path = library.index_path(cfg)
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("DROP TABLE local_imports")
    before = db_path.read_bytes()
    (legacy,) = library.local_inventory(cfg)
    assert legacy["source"] == "codex/id" and legacy["entries"] == 1 and not legacy["group"]
    assert all(legacy[k] is None for k in ("updated", "size", "stamp", "identity"))
    assert db_path.read_bytes() == before
    library.import_local(cfg, [("codex", record("id"), TEXT)])
    assert library.local_inventory(cfg)[0]["stamp"]
    path.write_bytes(lines(dict(role="user", content="Replacement")))
    library.import_sessions(cfg, "codex", session_ids=["id"])
    assert library.local_inventory(cfg) == [legacy]
    assert library.search(cfg, "Replacement")


def test_refresh_rechecks_consent_under_lock_after_replacement_or_forget(cfg):
    initial = record("selected")
    library.import_local(cfg, [("codex", initial, TEXT)])
    generation = library.local_inventory(cfg)[0]["generation"]
    pin = {"codex/selected": (initial.identity, initial.stamp, generation)}
    newer = lines(dict(role="assistant", content="Latest version"))
    replaced = record("selected", identity="c" * 64)
    with pytest.raises(click.ClickException, match="selection changed"):
        library.import_local(cfg, [("codex", replaced, newer)], expected=pin)
    current = record("selected", stamp="d" * 64)
    library.import_local(cfg, [("codex", current, newer)], expected=pin)
    assert library.local_inventory(cfg)[0]["generation"] == generation
    with pytest.raises(click.ClickException, match="selection changed"):
        library.import_local(cfg, [("codex", initial, TEXT)], expected=pin)
    assert library.search(cfg, "Latest") and not library.search(cfg, "Original")
    library.forget(cfg, "codex", "selected")
    with pytest.raises(click.ClickException, match="selection changed"):
        library.import_local(
            cfg,
            [("codex", current, newer)],
            expected={"codex/selected": (current.identity, current.stamp, generation)},
        )
    assert not library.local_inventory(cfg)


def test_pre_generation_metadata_migrates_on_import_only(cfg):
    selected = ("codex", record("selected"), TEXT)
    library.import_local(cfg, [selected])
    path = library.index_path(cfg)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            ALTER TABLE local_imports RENAME TO current_imports;
            CREATE TABLE local_imports (
                source TEXT PRIMARY KEY, label TEXT, updated REAL, size INTEGER, stamp TEXT, identity TEXT
            );
            INSERT INTO local_imports SELECT source, label, updated, size, stamp, identity FROM current_imports;
            DROP TABLE current_imports;
        """)
    before = path.read_bytes()
    (legacy,) = library.local_inventory(cfg)
    assert legacy["generation"] is None and legacy["stamp"] == selected[1].stamp
    assert path.read_bytes() == before
    assert library.import_local(cfg, [selected])["unchanged"] == 1
    (current,) = library.local_inventory(cfg)
    assert current["generation"] and dict(current, generation=None) == legacy


def test_invalid_selection_never_persists(cfg):
    selected = ("codex", record("sample"), TEXT)
    for batch in (
        [],
        [selected, selected],
        [("codex", record("../sibling"), TEXT)],
        [("codex", record("id", group="/private/secret"), TEXT)],
        [("codex", record("id", size=-1), TEXT)],
        [("codex", record("id", updated=float("nan")), TEXT)],
        [("codex", record("id", stamp="/secret"), TEXT)],
    ):
        with pytest.raises(click.ClickException):
            library.import_local(cfg, batch)
    assert not library.local_inventory(cfg)
    for offset, limit in [(-1, 1), (2**65, 50), (0, 0), (0, 101), (False, 1), (0, 0.5)]:
        with pytest.raises(click.ClickException):
            library.local_entries(cfg, "codex/sample", offset=offset, limit=limit)
