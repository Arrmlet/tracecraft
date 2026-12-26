"""Deterministic local ranking over the current, reconciled project records."""

from __future__ import annotations

import json
import math
import re
from collections import Counter

from tracecraft.replay import printable

_STOP = set(
    "a an and are as at be by can code could do does file files for from how i if in into is it "
    "its me my of on or our project should that the their this to use used using we what when "
    "where which who why will with would you fix add implement change update check review must "
    "need new work support make should decision decisions about was were have has src test tests "
    "py js ts go rs md json yml yaml".split()
)


def _terms(text):
    # Split qualified identifiers, paths, camelCase and punctuation the same way in both inputs.
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    terms = set()
    for word in re.findall(r"[^\W_]+", text.casefold()):
        if len(word) < 2 or word in _STOP:
            continue
        if len(word) > 5 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        terms.add(word)
    return terms


def _path(path):
    return re.sub(r":\d+(?::\d+)?$", "", path.replace("\\", "/").removeprefix("./")).casefold()


def _line(record):
    # Quote untrusted data, keep whole claims together with their evidence.
    def quote(field):
        return printable(json.dumps(record[field], ensure_ascii=False))

    prefix = f"Candidate {record['kind']} " if record.get("state") == "candidate" else ""
    line = f"{prefix}{quote('key')} = {quote('value')}"
    if record.get("source"):
        line += f" ({quote('source')})"
    return line


def recall(records, query, *, files=(), limit=3, budget=512, count_tokens=None):
    """Rank evidence without a model. Reject weak matches and skip whole over-budget records.

    The default meter uses UTF-8 bytes, a conservative bound for byte-level BPE.
    Callers may supply the exact tokenizer used by the target client.
    """
    if budget <= 0 or limit <= 0:
        raise ValueError("Positive limit and budget required")
    meter = count_tokens or (lambda text: len(text.encode("utf-8")))
    paths = {_path(f) for f in files if f.strip()}
    terms = _terms(query)
    path_terms = _terms(" ".join(paths))
    filenames = {p.rsplit("/", 1)[-1] for p in paths}
    docs = []
    df = Counter()
    for row in records:
        refs = row.get("sources") or [row.get("source")]
        sources = {_path(s) for s in [*refs, *row.get("files", [])] if s}
        key = _terms(row["key"])
        body = _terms(row["value"])
        evidence = _terms(" ".join(sources))
        df.update(key | body | evidence)
        docs.append((row, key, body, evidence, sources))

    def weight(term):
        return math.log1p((len(docs) + 0.5) / (df[term] + 0.5))

    scored = []
    for row, key, body, evidence, sources in docs:
        hits = terms & (key | body | evidence)
        exact = bool(paths & sources)
        suffix = any(
            a.endswith("/" + b) or b.endswith("/" + a) for a in paths for b in sources if a and b
        )
        path_hits = path_terms & (evidence | key)
        # Sharing a directory alone (e.g. two unrelated services under src/)
        # is not sufficient evidence for a recommendation.
        basename = any(p.rsplit("/", 1)[-1] in filenames for p in sources if p)
        if not (hits or exact or suffix or basename):
            continue
        # One incidental word buried in a long note is weak evidence.
        if not (exact or suffix or path_hits or hits & (key | evidence)):
            if len(hits) < 2 and len(terms) > 1:
                continue
        score = 10 * exact + 5 * suffix + 3 * basename + sum(weight(t) for t in path_hits)
        score += sum(weight(t) * (1 + 0.6 * (t in key) + 0.3 * (t in evidence)) for t in hits)
        scored.append((score, row))

    chosen = []
    context = ""
    skipped = 0
    for score, row in sorted(scored, key=lambda item: (-item[0], item[1]["key"])):
        candidate = (context + "\n" if context else "") + _line(row)
        if meter(candidate) > budget:
            skipped += 1
            continue
        chosen.append({**row, "score": round(score, 3)})
        context = candidate
        if len(chosen) == limit:
            break
    return {
        "items": chosen,
        "context": context,
        "budget": budget,
        "used": meter(context),
        "meter": "custom" if count_tokens else "utf8_bytes",
        "skipped_for_budget": skipped,
    }
