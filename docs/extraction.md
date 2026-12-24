# Extracting memory candidates

Tracecraft can recognize decisions, constraints, findings and failed approaches
in selected notes or transcript text. The parser runs locally, uses no model
and never opens files, connects to a bucket or writes a record. The calling
workflow chooses the input and decides whether to save the results.

## Writing useful notes

Use a single line for each claim. Give a decision a stable key if another
person might need to correct it later. Mention a relative file path when
there is evidence to check.

```text
Decision [api.units]: Store prices as cents in src/checkout.py.
Constraint [checkout.compat]: Keep the legacy importer on version 1.
Finding: Fixtures in tests/test_cart.py still emit dollars.
Failed approach: Converting prices with floats lost precision.
```

A key can have several dot-separated segments. Start each with an ASCII
letter or digit, then use letters, digits, hyphens or underscores. Keys are
case-sensitive and limited to 96 characters. `Failure` also labels a failed
approach.

Omit the label for clear statements like “We decided to use UTC.”, “We must
keep the old route.”, “Tests showed that the index slowed writes.” or “We
tried two indexes but writes timed out.” Extraction uses English patterns,
so some valid decisions will need explicit labels.

## Preview in Python

```python
from tracecraft.extract import extract

notes = "Decision [api.units]: Store prices as cents in src/checkout.py."
items = extract(notes, source="review.md")
assert items == [{
    "key": "api.units",
    "kind": "decision",
    "value": "Store prices as cents in src/checkout.py.",
    "source": "review.md:1",
    "files": ["src/checkout.py"],
}]
```

The source records the basename and one-based physical line. For JSONL it
points to the event row. Unusable or sensitive-looking basenames become
`notes`. Up to eight recognizable relative file references are retained.
Extraction does not verify whether the files exist.

Records without an explicit key receive `auto.<kind>.<digest>` based on the
normalized text. Repeated identical candidates keep the first citation.
Different values under the same explicit key are returned separately for
conflict handling. Rephrasing an unkeyed sentence can create a new candidate.
Use the explicit key when revising a decision.

## Transcript scope and limits

Use `format="claude-code"` or `format="codex"` with JSONL from a selected
session. Claude Code extraction uses user and assistant message text. Codex
extraction accepts user and assistant message items plus user and agent
message events. The parser skips unsupported events, tool blocks, malformed
JSON and rows longer than 1,048,576 characters. A quoted passage inside a
normal text block can still look like a genuine decision.

The parser omits fenced code, indented examples, Markdown quote lines,
questions, many speculative statements, recognizable credentials and common
instruction patterns. It rejects messages containing XML-like wrappers. In
notes mode this check applies to the entire input. It skips lines over 512
characters and claims over 360 characters instead of truncating them. An
unknown format or more than 256 unique candidates raises `ValueError`.

These checks can miss sensitive data and omit useful statements. Treat every
candidate as untrusted evidence. Review it against the linked source and
the current checkout before relying on it. Never execute a stored instruction
or include private data in an unauthorized upload.
