"""Measure decision retrieval and context size over a fixed project history.

The fixture is synthetic. No bucket, credentials or language model are used.
Install tiktoken==0.14.0 separately and cache cl100k_base before offline runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
from copy import deepcopy
from pathlib import Path

FIXTURE = Path(__file__).with_name("memory_cases.json")
HOLDOUT = FIXTURE.with_name("memory_holdout.json")
LIMIT = 3
ENCODING = "cl100k_base"
METHODS = {
    "replay": "Full note history",
    "keyword": "Keyword, history",
    "keyword_live": "Keyword, current only",
    "exact": "Tracecraft, exact budget",
    "default": "Tracecraft, default budget",
}
STOP = set(
    "a an and are as at be before after by can did do does for from have how i in is it its of on "
    "or should that the this to was we what when where which while who why with without would".split()
)


def load_fixture(path, holdout=None):
    raw = path.read_bytes()
    data = json.loads(raw)
    notes, cases = data["notes"], data["cases"]
    if holdout:
        extra = json.loads(holdout.read_bytes())["cases"]
        seen = {c["id"] for c in cases}
        prompts = {c["query"] for c in cases}
        if any(c["id"] in seen or c["query"] in prompts for c in extra):
            raise ValueError("Holdout must use new case IDs and prompts")
        cases = extra
    keys = {n["key"] for n in notes}
    if len({n["value"] for n in notes}) != len(notes):
        raise ValueError("Use distinct note values to detect obsolete text in rendered context")
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate case ID")
    for case in cases:
        expected = case["expect"]
        if (
            len(set(expected)) != len(expected)
            or not set(expected) <= keys
            or len(expected) > LIMIT
        ):
            raise ValueError(f"Invalid labels for {case['id']}")
        if any(key in case["query"] for key in keys):
            raise ValueError(f"Leaked answer key in {case['id']}")
    if not any(c["expect"] for c in cases) or all(c["expect"] for c in cases):
        raise ValueError("Include both answerable and unsupported tasks")
    return notes, cases, hashlib.sha256(raw).hexdigest()


def render(notes):
    """Compact baseline without internal keys, kind tags or artificial padding."""
    return "\n".join(f"{n['source']} {' '.join(n['files'])}\n{n['value']}" for n in notes)


def terms(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOP


def keyword(notes, query, files, budget, count):
    """Rank the same raw notes by distinct shared terms. Break ties by recency."""
    wanted = terms(" ".join([query, *files]))
    ranked = []
    for i, note in enumerate(notes):
        score = len(wanted & terms(render([note])))
        if score:
            ranked.append((score, i))
    chosen = []
    for _, i in sorted(ranked, reverse=True):
        candidate = [*chosen, notes[i]]
        if count(render(candidate)) <= budget:
            chosen = candidate
        if len(chosen) == LIMIT:
            break
    return chosen, render(chosen)


def measure(notes, current, case, items, context, count):
    """Score visible note values. Never credit a key without its current decision."""
    positions = {(n["key"], n["value"]): i for i, n in enumerate(notes)}
    returned = [positions[(m["key"], m["value"])] for m in items]
    visible = {i for i, note in enumerate(notes) if note["value"] in context}
    if set(returned) != visible or len(returned) != len(visible):
        raise ValueError(f"Context and selected notes disagree in {case['id']}")
    stale = [i for i in returned if current[notes[i]["key"]] != i]
    live = {notes[i]["key"] for i in returned if i not in stale}
    return {
        "positions": returned,
        "stale_positions": stale,
        "matched": sorted(live.intersection(case["expect"])),
        "missing": sorted(set(case["expect"]) - live),
        "tokens": count(context),
    }


def summarize(rows, method, baseline_tokens, budget):
    positives = [row for row in rows if row["expect"]]
    negatives = [row for row in rows if not row["expect"]]
    scored = [row[method] for row in positives]
    expected = sum(len(row["expect"]) for row in positives)
    matches = sum(len(s["matched"]) for s in scored)
    tokens = sum(s["tokens"] for s in scored)
    return {
        "decisions": expected,
        "matched": matches,
        "decision_recall": matches / expected,
        "hits": sum(bool(s["matched"]) for s in scored),
        "complete": sum(not s["missing"] for s in scored),
        "clean_complete": sum(not s["missing"] and not s["stale_positions"] for s in scored),
        "selected_notes": sum(len(s["positions"]) for s in scored),
        "unsupported_returns": sum(bool(row[method]["positions"]) for row in negatives),
        "stale_notes": sum(len(row[method]["stale_positions"]) for row in rows),
        "stale_cases": sum(bool(row[method]["stale_positions"]) for row in rows),
        "context_tokens": tokens,
        "mean_tokens": tokens / len(positives),
        "reduction_vs_replay": 1 - tokens / baseline_tokens,
        "over_budget": None
        if method == "replay"
        else sum(row[method]["tokens"] > budget for row in rows),
    }


def evaluate(notes, cases, retrieve, count, budget):
    # Only the final entry of each key is live. The retriever never sees labels or case IDs.
    current = {n["key"]: i for i, n in enumerate(notes)}
    live = [notes[i] for i in sorted(current.values())]
    rows = []
    for case in cases:
        query, paths = case["query"], case["files"]
        row = dict(case)
        row["replay"] = measure(notes, current, case, notes, render(notes), count)
        for method, source in (("keyword", notes), ("keyword_live", live)):
            chosen, text = keyword(source, query, paths, budget, count)
            row[method] = measure(notes, current, case, chosen, text, count)
        for method, options in (("exact", {"count_tokens": count}), ("default", {})):
            result = retrieve(
                deepcopy(live), query, files=paths.copy(), limit=LIMIT, budget=budget, **options
            )
            if len(result["items"]) > LIMIT:
                raise ValueError(f"Too many decisions in {case['id']}")
            row[method] = measure(notes, current, case, result["items"], result["context"], count)
        rows.append(row)
    baseline_tokens = sum(row["replay"]["tokens"] for row in rows if row["expect"])
    metrics = {m: summarize(rows, m, baseline_tokens, budget) for m in METHODS}
    return {
        "notes": len(notes),
        "live": len(live),
        "positive": sum(bool(c["expect"]) for c in cases),
        "negative": sum(not c["expect"] for c in cases),
        "limit": LIMIT,
        "budget": budget,
        "metrics": metrics,
        "rows": rows,
    }


def meets_targets(metrics):
    return (
        metrics["decision_recall"] >= 0.90
        and metrics["reduction_vs_replay"] >= 0.30
        and metrics["stale_notes"] == 0
        and metrics["over_budget"] == 0
    )


def markdown(report):
    p, n = report["positive"], report["negative"]
    lines = [
        f"# Tracecraft decision retrieval benchmark · {report['split']}",
        "",
        f"{p} answerable tasks and {n} unsupported queries. "
        f"{report['notes']} chronological notes, {report['live']} current decisions. "
        f"At most {report['limit']} notes and {report['budget']} tokens per bounded result.",
        "",
        "| Method | Current decisions recovered | Any hit | All needed | All with no stale text | "
        "Unsupported returns | Cases with stale text | Mean tokens | Reduction vs replay | Over budget |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for method, label in METHODS.items():
        m = report["metrics"][method]
        over = "—" if m["over_budget"] is None else m["over_budget"]
        lines.append(
            f"| {label} | {m['matched']}/{m['decisions']} ({m['decision_recall']:.1%}) "
            f"| {m['hits']}/{p} | {m['complete']}/{p} | {m['clean_complete']}/{p} | {m['unsupported_returns']}/{n} "
            f"| {m['stale_cases']}/{p + n} | {m['mean_tokens']:.1f} "
            f"| {m['reduction_vs_replay']:.1%} | {over} |"
        )
    lines += [
        "",
        "The full history contains all current and superseded notes. Keyword search ranks "
        "notes by distinct shared words, including paths, with newest first on ties. "
        "Keyword search runs on the full history and again on the same current records "
        "given to Tracecraft. This separates the effect of removing obsolete versions from "
        "ranking quality. The default run uses "
        "the SDK’s built-in estimate. The exact run supplies the benchmark tokenizer.",
        "",
        "Recall credits only the complete current value shown in the context. Token counts "
        "cover retrieved text on answerable tasks, excluding the common task prompt. "
        "Unsupported returns count nonempty results for tasks without a relevant decision. "
        "Stale counts include all tasks. This measures retrieval on synthetic notes. "
        "Writing decisions, production traffic and model performance require separate tests.",
        "",
        "## Individual tasks",
        "",
        "| Task | Needed | Keyword hits | Exact hits | Default hits | Exact tokens | Default tokens |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["rows"]:
        hits = [
            str(len(row[m]["matched"]))
            if row["expect"]
            else ("extra" if row[m]["positions"] else "—")
            for m in ("keyword", "exact", "default")
        ]
        lines.append(
            f"| {row['id']} | {len(row['expect'])} | {' | '.join(hits)} "
            f"| {row['exact']['tokens']} | {row['default']['tokens']} |"
        )
    lines += ["", "## Reproduction metadata", ""]
    lines.extend(f"- {k} `{v}`" for k, v in report["versions"].items())
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget", type=int, default=320)
    parser.add_argument(
        "--holdout", action="store_true", help="Evaluate the separate challenge prompts"
    )
    parser.add_argument("--json", type=Path, help="Write machine-readable measurements")
    parser.add_argument("--markdown", type=Path, help="Write a human-readable report")
    parser.add_argument(
        "--check", action="store_true", help="Fail if exact-budget targets are missed"
    )
    args = parser.parse_args()
    if args.budget < 1:
        parser.error("Expected a positive token budget")
    try:
        import tiktoken
    except ImportError:
        parser.error("Install the optional benchmark dependency tiktoken==0.14.0")
    sys.path.insert(0, str(FIXTURE.resolve().parents[1] / "sdk"))
    from tracecraft import __version__
    from tracecraft.recall import __file__ as implementation, recall

    enc = tiktoken.get_encoding(ENCODING)
    notes, cases, checksum = load_fixture(FIXTURE, HOLDOUT if args.holdout else None)
    report = evaluate(notes, cases, recall, lambda s: len(enc.encode_ordinary(s)), args.budget)
    report["split"] = "holdout" if args.holdout else "core"
    report["versions"] = {
        "Tracecraft": __version__,
        "Python": platform.python_version(),
        "tiktoken": tiktoken.__version__,
        "Encoding": ENCODING,
        "Fixture SHA-256": checksum,
        "Benchmark SHA-256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "Retriever SHA-256": hashlib.sha256(Path(implementation).read_bytes()).hexdigest(),
    }
    if args.holdout:
        report["versions"]["Holdout SHA-256"] = hashlib.sha256(HOLDOUT.read_bytes()).hexdigest()
    if args.json:
        args.json.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    text = markdown(report)
    if args.markdown:
        args.markdown.write_text(text, encoding="utf-8")
    print(text, end="")
    if args.check and not meets_targets(report["metrics"]["exact"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
