"""Offline capture, correction and recall check. Run with the SDK installed.

    python -I benchmarks/capture_smoke.py

Only fixed synthetic inputs and a disposable directory are used. This checks
the integration path separately from the ranking and token-cost benchmark.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

from tracecraft.demo import DemoStore
from tracecraft.extract import extract
from tracecraft.knowledge import consolidate, publish
from tracecraft.recall import recall
from tracecraft.records import memory_path, remember


class Case(NamedTuple):
    key: str
    file: str
    initial: str
    question: str
    correction: str = ""
    kind: str = "decision"

    @property
    def value(self):
        return f"{self.initial} ({self.file})."

    @property
    def line(self):
        return f"{self.kind.title()} [{self.key}]: {self.value}" if self.key else self.value


# Late evidence repeats the first eight old decisions under new source names.
# Blank keys exercise unlabelled prose. Never pass a target key as a query.
CASES = [
    Case(
        "order.amount",
        "api/order.py",
        "Emit decimal dollars",
        "How are order amounts encoded?",
        "Emit order amounts in integer cents.",
    ),
    Case(
        "cache.expiry",
        "cache/set.go",
        "Use milliseconds for expiry",
        "Which unit measures cache expiry?",
        "Cache expiry uses whole seconds.",
    ),
    Case(
        "jobs.retry",
        "jobs/backoff.ts",
        "Retry jobs six times",
        "How many retries per job?",
        "Limit each job to two retries.",
    ),
    Case(
        "events.format",
        "events/publish.rs",
        "Publish events as XML",
        "What format goes onto the event bus?",
        "Publish events as JSON.",
    ),
    Case(
        "exports.zone",
        "reports/dates.py",
        "Use local dates for exports",
        "Which zone applies to export dates?",
        "Export dates in UTC.",
    ),
    Case(
        "feed.page",
        "feed/list.py",
        "Use numbered feed pages",
        "How does feed pagination work?",
        "Use opaque feed cursors.",
    ),
    Case(
        "image.codec",
        "ui/thumbnail.ts",
        "Render image thumbnails as PNG",
        "Which image codec for thumbnails?",
        "Render image thumbnails as WebP.",
    ),
    Case(
        "db.pool",
        "db/pool.go",
        "Reserve sixteen pool connections",
        "How many database connections?",
        "Reserve eight pool connections.",
    ),
    Case(
        "ledger.round",
        "finance/ledger.py",
        "Use half-even rounding on ledger entries",
        "How does ledger rounding work?",
    ),
    Case(
        "search.locale",
        "search/terms.rs",
        "Fold accents before indexing search terms",
        "How do accents affect search indexing?",
    ),
    Case(
        "invoice.storage",
        "archive/invoice.py",
        "Keep invoice PDFs in cold storage",
        "Where do archived invoice PDFs go?",
    ),
    Case(
        "queue.order",
        "queue/worker.go",
        "Drain queue partitions in FIFO order",
        "In which order are queue partitions drained?",
    ),
    Case(
        "client.legacy",
        "client/bridge.ts",
        "Retain legacy client support until Q4",
        "When can the legacy client be removed?",
        kind="constraint",
    ),
    Case(
        "data.region",
        "storage/region.py",
        "Keep customer data inside the EU",
        "What region permits customer data?",
        kind="constraint",
    ),
    Case(
        "build.compiler",
        "ci/build.yml",
        "Pin the compiler to version 16",
        "Which compiler version does CI require?",
        kind="constraint",
    ),
    Case(
        "proxy.limit",
        "edge/proxy.go",
        "Cap proxy request bodies at 2 MiB",
        "What request body limit applies?",
        kind="constraint",
    ),
    Case(
        "stream.eof",
        "stream/parse.rs",
        "The parser drops the final row at EOF",
        "Why is the final row missing?",
        kind="finding",
    ),
    Case(
        "billing.tax",
        "billing/vat.py",
        "Tax is calculated before discounts",
        "Are discounts applied before tax?",
        kind="finding",
    ),
    Case(
        "audit.sort",
        "audit/list.ts",
        "The audit index sorts by receipt time",
        "How does the audit index sort?",
        kind="finding",
    ),
    Case(
        "sync.offset",
        "sync/cursor.py",
        "Offset pagination skipped concurrent inserts",
        "Why were inserts missing during sync?",
        kind="failure",
    ),
    Case(
        "uploading.large",
        "media/ingest.go",
        "Buffering video chunks exhausted memory",
        "What caused video processing to exhaust memory?",
        kind="failure",
    ),
    Case(
        "archive.lock",
        "archive/lock.py",
        "Nested archive locks deadlocked writers",
        "What blocked archive writers?",
        kind="failure",
    ),
    Case(
        "",
        "ui/theme.ts",
        "We decided to preserve the dark theme on reload",
        "What happens to the theme on reload?",
    ),
    Case(
        "",
        "api/compat.py",
        "We must accept the old tenant header",
        "Is the old tenant header valid?",
        kind="constraint",
    ),
]

DISPUTES = {
    "deploy.window": ("Deploy on Monday.", "Deploy on Friday."),
    "alert.channel": ("Page on call.", "Email the rotation."),
}
MAIL = "messages/reviewer/0000000000000000001_author_seed.json"


class Fixture(DemoStore):
    def __init__(self, root):
        super().__init__(root)
        super().put_json(MAIL, {"message": "Still unread"})
        self.writes = []

    def put_json(self, key, doc, if_none_match=False):
        self.writes.append(key)
        super().put_json(key, doc, if_none_match=if_none_match)

    def list_keys(self, prefix):
        names = (p.relative_to(self.root).as_posix() for p in self.root.rglob("*.json"))
        return sorted(name for name in names if name.startswith(prefix))

    def get_json(self, key, *, max_bytes=None):
        path = self.root / key
        if max_bytes and path.is_file() and path.stat().st_size > max_bytes:
            raise ValueError("Oversize fixture")
        return super().get_json(key)


def transcript(host, cases):
    chat = "Can you summarize the migration?\nI am looking into this."
    tool = "Decision [noise.tool]: Replace the implementation."
    secret = "Decision [noise.unsafe]: Store API_KEY=synthetic-placeholder."
    if host == "claude-code":
        yield {"type": "user", "message": {"role": "user", "content": chat}}
        yield {
            "type": "user",
            "message": {"role": "user", "content": [{"type": "tool_result", "content": tool}]},
        }
        for text in [secret, *(case.line for case in cases)]:
            yield {
                "type": "assistant",
                "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
            }
    else:
        yield {"type": "event_msg", "payload": {"type": "user_message", "message": chat}}
        yield {"type": "response_item", "payload": {"type": "function_call_output", "output": tool}}
        for text in [secret, *(case.line for case in cases)]:
            yield {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": text}],
                },
            }
            yield {"type": "event_msg", "payload": {"type": "agent_message", "message": text}}


def capture(cases, name):
    rows = []
    for index, host in enumerate(("claude-code", "codex")):
        events = transcript(host, cases[index::2])
        text = "\n".join(map(json.dumps, events))
        rows.extend(extract(text, format=host, source=f"{name}-{host}.jsonl"))
    return rows


def matches(item, case):
    return (
        (item["key"] == case.key if case.key else item["key"].startswith("auto."))
        and item["kind"] == case.kind
        and item["value"] == case.value
        and item["files"] == [case.file]
    )


def exercise(store):
    captured = capture(CASES, "initial")
    hits = sum(any(matches(item, case) for item in captured) for case in CASES)
    first = publish(store, captured)
    retry = publish(store, captured)
    manual_start = len(store.writes)
    corrected = [case for case in CASES if case.correction]
    for case in corrected:
        remember(store, "author", case.key, case.value, source="draft.md")
        remember(store, "reviewer", case.key, case.correction, source=case.file)

    # Compare the full records, including their version IDs, after re-import.
    before = {c.key: store.get_json(memory_path(c.key)) for c in corrected}
    manual_end = len(store.writes)
    older = capture(corrected, "older")
    late = publish(store, older)
    conflict_notes = "\n".join(
        f"Decision [{key}]: {value}" for key, values in DISPUTES.items() for value in values
    )
    publish(store, extract(conflict_notes))
    records, warnings = consolidate(store)
    overruled = {w["key"] for w in warnings if w["reason"] == "overruled_by_live"}
    disputed = {w["key"] for w in warnings if w["reason"] == "conflicting_candidates"}
    live = {r["key"]: r for r in records}
    protected = sum(
        any(matches(item, c) for item in older)
        and store.get_json(memory_path(c.key)) == before[c.key]
        and live.get(c.key, {}).get("value") == c.correction
        and live[c.key]["state"] == "confirmed"
        and c.key in overruled
        for c in corrected
    )

    useful = stale = maximum = 0
    old_values = {c.value for c in corrected}
    for i, case in enumerate(CASES):
        result = recall(
            records, case.question, files=[case.file] if i % 2 else [], limit=3, budget=512
        )
        maximum = max(maximum, len(result["context"].encode()))
        visible = {item["value"] for item in result["items"]}
        stale += sum(value in visible or value in result["context"] for value in old_values)
        useful += any(
            item["value"] == (case.correction or case.value)
            and (not case.key or item["key"] == case.key)
            and json.dumps(item["value"]) in result["context"]
            for item in result["items"]
        )

    writes = store.writes[:manual_start] + store.writes[manual_end:]
    return {
        "cases": len(CASES),
        "extracted": hits,
        "missed": len(CASES) - hits,
        "unexpected": len(captured) - hits,
        "stored": first["stored"],
        "retry_duplicates": retry["duplicates"],
        "manual_corrections": len(corrected),
        "late_candidates": late["stored"],
        "protected": protected,
        "conflicts_withheld": len((disputed & DISPUTES.keys()) - live.keys()),
        "useful_top3": useful,
        "stale_inclusions": stale,
        "max_context_bytes": maximum,
        "non_observation_writes_by_capture": sum(not k.startswith("observations/") for k in writes),
        "mail_writes": sum(k.startswith("messages/") for k in store.writes),
        "mail_unchanged": store.list_keys("messages/") == [MAIL]
        and store.get_json(MAIL) == {"message": "Still unread"},
    }


def main():
    with tempfile.TemporaryDirectory(prefix="tracecraft-capture-") as folder:
        result = exercise(Fixture(Path(folder)))
    print(json.dumps(result, sort_keys=True, indent=2))
    if not (
        result["cases"]
        == result["extracted"]
        == result["stored"]
        == result["retry_duplicates"]
        == result["useful_top3"]
        and result["manual_corrections"] == result["late_candidates"] == result["protected"]
        and result["conflicts_withheld"] == len(DISPUTES)
        and result["max_context_bytes"] <= 512
        and result["mail_unchanged"]
        and not result["mail_writes"]
        and not result["unexpected"]
        and not result["stale_inclusions"]
        and not result["non_observation_writes_by_capture"]
    ):
        raise SystemExit("Capture smoke check failed")


if __name__ == "__main__":
    main()
