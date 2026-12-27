"""Check the scoring logic independently of the optional tokenizer and SDK."""

import json

import pytest

import memory_bench as bench


def note(key, value):
    return {"key": key, "value": value, "files": ["src/tasks.py"], "source": "tasks.md"}


@pytest.fixture
def project():
    notes = [
        note("retry", "One attempt"),
        note("retry", "Two attempts"),
        note("queue", "Use FIFO"),
    ]
    cases = [
        {"id": "pair", "query": "attempts and FIFO", "files": [], "expect": ["retry", "queue"]},
        {"id": "none", "query": "theme", "files": [], "expect": []},
    ]
    return notes, cases


def test_splits_are_disjoint_and_cover_corrections():
    history, cases, digest = bench.load_fixture(bench.FIXTURE)
    notes, extra, checksum = bench.load_fixture(bench.FIXTURE, bench.HOLDOUT)
    assert digest == checksum and history == notes
    assert len(history) > len({n["key"] for n in history})
    assert len(cases) >= 20
    assert {c["id"] for c in extra}.isdisjoint(c["id"] for c in cases)
    for split in (cases, extra):
        assert any(len(c["expect"]) > 1 for c in split)
        assert any(not c["files"] and c["expect"] for c in split)
        assert any(not c["expect"] for c in split)


@pytest.mark.parametrize("problem", ["duplicate", "key", "missing"])
def test_fixture_rejects_ambiguous_labels(tmp_path, project, problem):
    notes, cases = project
    if problem == "duplicate":
        cases.append(cases[0])
    elif problem == "key":
        cases[0]["query"] = "retry"
    else:
        cases[0]["expect"] = ["missing"]
    file = tmp_path / "cases.json"
    file.write_text(json.dumps({"notes": notes, "cases": cases}))
    with pytest.raises(ValueError):
        bench.load_fixture(file)


def test_old_note_cannot_score_as_current(project):
    notes, cases = project
    stale = bench.measure(notes, {"retry": 1}, cases[0], notes[:1], notes[0]["value"], len)
    assert stale["stale_positions"] == [0]
    assert stale["matched"] == []
    with pytest.raises(ValueError, match="disagree"):
        bench.measure(notes, {"retry": 1}, cases[0], [notes[1]], notes[0]["value"], len)


def test_keyword_recency_tie_and_context_budget(project):
    notes, _ = project
    budget = len(bench.render([notes[-1]]))
    picked, text = bench.keyword(notes, "tasks", [], budget, len)
    assert picked == [notes[-1]] and len(text) == budget
    assert bench.keyword(notes, "tasks", [], budget - 1, len) == ([], "")


def test_case_denominators_budget_and_stale_counts(project):
    notes, cases = project
    calls = []

    def retrieve(records, query, *, files, limit, budget, count_tokens=None):
        assert records == notes[1:] and not files and limit == 3 and budget == 100
        calls.append(count_tokens)
        # Always return a single current item, including for an unknown question.
        return {"items": records[:1], "context": records[0]["value"]}

    report = bench.evaluate(notes, cases, retrieve, len, 100)
    assert calls == [len, None, len, None]
    m = report["metrics"]["exact"]
    assert m["hits"] == 1 and m["complete"] == 0 and m["decision_recall"] == 0.5
    assert m["unsupported_returns"] == 1
    assert m["context_tokens"] == len("Two attempts")
    replay = report["metrics"]["replay"]
    assert replay["stale_cases"] == 2 and replay["clean_complete"] == 0
    assert replay["decision_recall"] == 1
    assert not bench.meets_targets(m)


def test_targets_include_stale_and_over_budget():
    result = dict(decision_recall=0.9, reduction_vs_replay=0.3, stale_notes=0, over_budget=0)
    assert bench.meets_targets(result)
    assert not bench.meets_targets(dict(result, stale_notes=1))
    assert not bench.meets_targets(dict(result, over_budget=1))
