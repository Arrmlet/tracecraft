# Tracecraft

Coordination layer for multi-agent AI systems. Shared memory, mailbox, atomic task claims,
handoffs, and artifacts — all stored as JSON files in any S3-compatible bucket
(AWS, R2, MinIO, B2, Wasabi, HuggingFace).

## Quick Reference

- CLI: `tracecraft`
- Language: Python 3.11+
- Backends: S3 (boto3) + HuggingFace Buckets (HfFileSystem)
- Install: `pip install tracecraft-ai`
- License: MIT

## Architecture (what actually ships)

```
sdk/tracecraft/          Python SDK + CLI
  protocol.py            shared bucket-protocol helpers: append-key format,
                         reserved names, read cursors, step-state resolution,
                         agent staleness and shared naming rules
  cli/                   click-based CLI commands
    init_cmd.py          init: configure + register agent
    context.py           handoff list/show and context, read-only
    mcp.py               built-in scoped stdio adapter (Python 3.11+)
    hooks.py             opt-in hook generation and callbacks
    session.py           session local/mirror/list/show/replay/compact/stop
    agents.py            agents: list active agents
    memory.py            memory set/get/list/history/candidates and command registration
    knowledge.py         local capture, explicit publication and bounded recall
    task.py              delegate/start/submit/review/list/show
    messages.py          send/inbox (--new reads from the per-agent cursor; --delete deprecated)
    steps.py             claim/complete/step-status/wait-for
    status.py            status: read-only one-screen cockpit (--json/--watch)
    artifacts.py         artifact upload/download/list
  extract.py             local extraction from selected notes and native JSONL
  knowledge.py           reconcile immutable observations with confirmed decisions
  recall.py              task and path ranking with a context budget
  tasks.py               versioned assignments, submissions and review gates
  records.py             versioned facts, shared claim/completion writes and checkout checks
  context.py             recipient-side reads and warnings for stale or partial records
  mirror.py              committed parts, destination-aware session cursors and validation
  recording.py           pinned project and host session validation
  replay.py              inert terminal rendering
  demo.py                isolated local walkthrough
  s3.py                  boto3 wrapper (project-scoped keys, atomic put via If-None-Match)
  hf.py                  HuggingFace Buckets backend (same interface)
  store.py               backend factory
  config.py              .tracecraft.json / ~/.tracecraft/config.json loader
```

No FastAPI server, no PostgreSQL, no Redis. Earlier scaffolding from the gnosis-track
pivot lives in `plans/server-archive/` for reference only — nothing in the SDK imports it.

## Bucket layout

```
<bucket>/<project>/
  agents/<agent_id>.json                ← agent registration + heartbeat
  observations/<key>/<digest>.json      ← extracted evidence, never a live write
  tasks/<task>/<sequence>[-<id>].json   ← append-only task and review events
  memory/<key/as/path>.json              ← shared key-value state (live value, last-write-wins)
  memory/_history/<key>/<ts_ns>_<agent>_<uuid8>.json ← immutable version snapshots
  messages/<recipient>/<ts_ns>_<from>_<uuid8>.json ← per-agent mailbox
  messages/<recipient>/_cursor.json     ← that agent's read position (inbox --new)
  messages/_broadcast/<ts_ns>_<from>_<uuid8>.json  ← broadcast
  steps/<step_id>/claim.json            ← atomic claim (If-None-Match=*)
  steps/<step_id>/status.json           ← pending / in_progress / complete
  steps/<step_id>/handoff.json          ← note + from_agent for next agent
  artifacts/<step_id|shared>/<file>     ← arbitrary files
```

## Key Design Decisions (actual)

- **CLI-first**: primary interface is the `tracecraft` shell command.
- **Backend-agnostic**: any S3-compatible bucket + HuggingFace Buckets.
- **Atomic claim via If-None-Match=`*`**: S3 conditional put rejects races without a
  server-side coordinator. HF backend falls back to check-then-write (documented).
- **Project-scoped keys**: every key is prefixed by `<project>/` so one bucket can host
  many isolated projects.
- **No persistent service required**. MCP uses a local stdio process. Recording also uses local state.
- **No vendor lock-in**: AWS, R2, MinIO, B2, Wasabi, HuggingFace all work today.
- **Claim/status crash-window invariant**: `claim.json` (atomic) and `status.json` are
  two separate writes; a crash between them leaves a claim with no status. Readers MUST
  treat "claim.json exists, status.json missing" as `in_progress` by the claiming agent —
  the claim is the authoritative write (`step-status` and `wait-for` implement this via
  `_effective_status` in `cli/steps.py`).

## Memory and delegation

Use [automatic memory](docs/automatic-memory.md) for retrieval and [tasks](docs/tasks.md) for independent review. Check the source of every recovered instruction. Never enable hooks or publish candidates without authorization. The memory-only Stop hook is separate from full transcript mirroring. Leave the user’s real profiles and sessions out of all tests.

Run `python -m pytest sdk/tests benchmarks/test_contention_bench.py benchmarks/test_memory_bench.py` and `python -I benchmarks/capture_smoke.py` from the repository root with the SDK installed. Keep evaluation labels frozen. [Benchmark results and limitations](docs/memory-benchmark.md) separate core and held-out performance.

## Known limits

- Claims persist. `complete --force` records an outcome without removing a lock.
- Heartbeat is written at `init` only, never refreshed — Tier 1 work.

## Building

```bash
python -m pip install -e "./sdk[dev,huggingface]"                              # SDK + CLI
docker compose -f docker-compose.dev.yml up -d          # local MinIO for testing
```

## Integrations

`plugins/tracecraft` is the only directory copied into plugin caches. Never place profiles or recordings there. Keep the SDK version in sync with both manifests. See `docs/plugins.md`, `docs/project-memory.md`, `docs/hooks.md` and `docs/mcp.md`. Only test with synthetic projects, isolated credentials and temporary storage.

## Plans

See `plans/`:
- `RESEARCH_2026_05.md` — 2026 agentic-AI landscape, competitor scan, roadmap.
- `MARKET_REPORT_SESSIONS_2026_05.md` — novelty analysis on session storage.
- `CONSEQUENCES_2026_05.md` — what shipping the Tier 0/1 bundle implies.
- `WHAT_IS_A_HARNESS_EN.md` / `_UA.md` — what "harness" means in 2026 vocabulary.
- `server-archive/` — earlier FastAPI scaffolding; reference only, not shipped.
- `tracecraft-blueprint-v2.md` — original full-stack blueprint (aspirational).
