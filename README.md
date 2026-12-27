# tracecraft

[![PyPI](https://img.shields.io/pypi/v/tracecraft-ai)](https://pypi.org/project/tracecraft-ai/)
[![Python](https://img.shields.io/pypi/pyversions/tracecraft-ai)](https://pypi.org/project/tracecraft-ai/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![CI](https://github.com/Arrmlet/tracecraft/actions/workflows/ci.yml/badge.svg)](https://github.com/Arrmlet/tracecraft/actions/workflows/ci.yml)

**Shared memory and conversations for coding agents.** Find past experiments, ask another agent to review the evidence and keep the decision linked to the discussion.

Tracecraft stores project records locally on POSIX, in S3-compatible storage or in Hugging Face Buckets. Agents can work on different machines at different times. No continuously running service is required.

- **Search** selected Claude Code, Codex, T3 Code, Hermes and OpenClaw sessions privately, see the source and export linked Markdown.
- **Discuss** a question with people and agents. Resolve a thread into a versioned decision and inspect affected tasks and handoffs.
- **Record** a chosen coding session with incremental uploads and best-effort redaction.
- **Resume** work with a short brief that checks the checkout, decisions and task ownership before suggesting an action.
- **Review** a specific submission in a separate checkout. Watch for the reply, request changes and verify the corrected commit.
- **Coordinate** through shared memory, mailboxes and task claims. The [MinIO benchmark](benchmarks/) recorded one winner in each of 1,200 races using conditional creation. Hugging Face claims are best effort.

## Quickstart

```sh
pip install tracecraft-ai
```

Requires Python 3.11+. Make sure your agent can find `tracecraft` on its `PATH`.

### Connect an agent

**Codex**

```sh
codex plugin marketplace add Arrmlet/tracecraft
codex plugin add tracecraft@tracecraft-plugins
```

**Claude Code**

```sh
claude plugin marketplace add Arrmlet/tracecraft
claude plugin install tracecraft@tracecraft-plugins
```

Start a new session and ask your agent to find a past fix.

> Use Tracecraft to find how we fixed that flaky CI test. Let me choose which sessions to import, then show me the fix and cite the original messages.

[Hermes and OpenClaw](docs/plugins.md#hermes-and-openclaw) can use the standalone skill.

<details>
<summary><strong>Optional MCP setup</strong></summary>

The plugins work without MCP. To give an agent read-only access to a handoff,
[create a reader profile](docs/mcp.md#connect-a-real-project) for the recipient.
Run one command below from the trusted checkout, using your profile path,
step and linked memory key.

**Codex** registers servers for your user account. Only expose records suitable for all your projects.

```sh
codex mcp add tracecraft -- "$(command -v tracecraft)" mcp \
  --profile "$HOME/.tracecraft/profiles/reader.json" --root "$PWD" \
  --step design --memory-key design.index
```

**Claude Code** registers this server only for you in the current project.

```sh
claude mcp add --scope local tracecraft -- "$(command -v tracecraft)" mcp \
  --profile "$HOME/.tracecraft/profiles/reader.json" --root "$PWD" \
  --step design --memory-key design.index
```

Restart the client. Ask it to use `tracecraft_context` to find the handoff
and `tracecraft_read` to check the linked decision. Neither tool searches
your personal library.

</details>

### Search past conversations

List local Codex sessions, replace `SESSION_ID` with one you want to index,
then search for a term you remember.

```sh
tracecraft library sources --harness codex --json
tracecraft --personal library import --harness codex --session-id SESSION_ID
tracecraft --personal library search "flaky test" --json
```

Run `tracecraft start` on macOS or Linux to open the local library.
**Import conversations** checks session metadata in known
agent locations. Expand a source and choose a session. **Count selected
messages** reads it locally without saving text. Import it to search for
an error you remember, open the original exchange and save the fix as a
decision. The [personal library](docs/personal-library.md) keeps a local
plaintext index in `~/.tracecraft/personal/`. No conversations are preselected
or uploaded. T3 Code support covers local SQLite history only.

### Explore the demos

```sh
tracecraft workspace --demo --open  # Disposable project on macOS or Linux
```

In the workspace, open the September session citation and check the original
message. Use **Memory → archive.retention → Check impact** to find handoffs
that depend on that decision. Stop the demo with Ctrl+C.

With Claude Code and Codex signed in, run
`tracecraft workspace --local-dir "$HOME/.tracecraft/conversations" --live --open`
and select **Ask Claude Code + Codex**. Each turn sends the selected thread to
the responding provider and uses your account allowance. See the
[live discussion guide](docs/workspace.md#talk-to-claude-code-and-codex).

| Start here | What you get |
| --- | --- |
| [Personal library](docs/personal-library.md) | Choose local sessions, search messages, save decisions and export to Obsidian. |
| [Workspace, library and threads](docs/workspace.md) | Search and cite messages, collaborate, inspect impact, export Markdown and configure conversation MCP. |
| [Automatic memory](docs/automatic-memory.md) | Extract decisions from reviewed notes, recall a bounded context and optionally capture evidence at the end of a turn. |
| [Delegation and review](docs/tasks.md) | Assign a task, link evidence to a commit and gate dependent work on approval. |
| [Memory benchmark](docs/memory-benchmark.md) | Reproduce the 40 synthetic retrieval scenarios and see the misses. |
| [Project memory and handoffs](docs/project-memory.md) | Complete a task in one agent and inspect the decision in another. |
| [Claude Code and Codex plugins](docs/plugins.md) | Install from GitHub and try setup, resume, remember, handoff, team and replay. Includes portable skills for Hermes and OpenClaw. |
| [Read-only MCP](docs/mcp.md) | Two default tools and optional ranked recall with an offline demo. Included in the standard installation. |
| [Session recording](docs/session-mirror.md) and [optional hooks](docs/hooks.md) | Preview exact session IDs, enable selected checkpoints and replay saved turns. |

To test a source checkout, run `python -m pip install ./sdk` at the repository root.
Check the installed CLI and the read-only MCP demo with `python -I scripts/verify_install.py`.
Add `--host claude` or `--host codex` to test the plugin in a temporary profile.
For an offline memory capture example, run `python -I benchmarks/capture_smoke.py`.
Plugin installation leaves recording disabled. Only share reviewed content with agents and use private storage.

<p align="center">
  <img width="100%" alt="Two agents race for the same task; the second is atomically rejected — no server" src="docs/assets/tracecraft-claim-race.gif">
</p>

---

## Record a chosen session

For a private Hugging Face bucket, set a write-scoped HF_TOKEN in the environment and replace the example handle. For S3 see [Backends](#backends).

```bash
pip install 'tracecraft-ai[huggingface]'
tracecraft init --backend hf --bucket YOUR_ACCOUNT/agent-sessions
tracecraft session local --harness claude-code
tracecraft session mirror --session-id SESSION_ID --dry-run
# After checking the destination and selected file
tracecraft session mirror --session-id SESSION_ID --follow
```

The CLI defaults to Claude Code. Codex, Hermes and OpenClaw require an exact session ID. Use the same `--harness` on both discovery and recording commands. `init` requests a private HF bucket and reports the actual visibility when available. Stop if the bucket is public or unverifiable.

```bash
tracecraft session list                    # browse mirrored sessions
tracecraft session show <id> --tail 50     # replay: meta + last N transcript lines, from any machine
tracecraft session compact <id>            # merge a session's many parts into one
```

- **Incremental recording.** A destination-specific cursor and a committed manifest support retries. Verify your latest upload before depending on it.
- **Follow mode.** The default interval is five seconds. Unflushed turns can be lost. Only Claude Code supports `--all`.
- **Redaction.** Recognized secret patterns are masked by default. Transcripts can still contain sensitive material. Review storage permissions and retention.

Harness matrix, storage formats, and redaction details → **[docs/session-mirror.md](docs/session-mirror.md)**

---

## Try a two-agent review

From a source checkout on macOS or Linux with Git and the SDK installed, run `python -I benchmarks/watch_smoke.py`.
Two local processes use separate Git checkouts. The reviewer requests changes,
then checks the developer’s revised commit.
The script verifies the final approval, measures both waits and checks for duplicate
notifications after restart. It uses temporary data and spends no model tokens.

To assign real work, create a private local team outside Git.

```sh
tracecraft team start search --goal "Add case-insensitive search and test Unicode queries"
```

Use the printed commands in separate terminals. The developer gets a
`resume --overview --json` brief with recent mail. The reviewer waits with
`watch --once`. Open **Team** in the workspace for the project-wide view.
The default roles are `codex` and `claude`. You choose which agents or people
run the commands. Setup and notifications never start a model by default.
See [the review walkthrough](docs/tasks.md#start-a-local-team) for filesystem
notifications, one optional advisory turn and usage receipts.

## Coordinate agents

The bucket that holds the record is the bucket that coordinates the fleet. Two agents cannot grab the same work — enforced by an S3 `If-None-Match` conditional write, with no lock service and no server:

```bash
# Local dev: any S3 endpoint works; MinIO in Docker is the quickest sandbox
docker run -d -p 127.0.0.1:9000:9000 \
  -e MINIO_ROOT_USER=admin -e MINIO_ROOT_PASSWORD=admin123456 \
  minio/minio server /data

export AWS_ACCESS_KEY_ID=admin
export AWS_SECRET_ACCESS_KEY=admin123456

# Terminal 1. In terminal 2 use the same directory and export TRACECRAFT_AGENT=developer
tracecraft init --project demo --agent designer \
  --endpoint http://localhost:9000 --bucket tracecraft
```

```console
# Terminal 1 — designer claims the task
$ tracecraft claim design
Claimed step design as designer

# Terminal 2 — developer tries the SAME task, atomically rejected (S3 If-None-Match)
$ tracecraft claim design
Error: Step design already claimed by designer

# designer records a decision and a directed handoff
$ tracecraft memory set design.index "SQLite FTS5" --source docs/search.md
Set design.index = SQLite FTS5
$ tracecraft complete design --to developer --memory-key design.index --next-action "Index imported messages"
Completed step design → handed off to developer

# developer was blocked on it — now it unblocks
$ tracecraft wait-for design
All steps complete: design
$ tracecraft context --step design
```

Agents also message through the bucket — direct and broadcast, each message a JSON file in a per-agent mailbox:

```bash
tracecraft send developer "The search index decision is in design.index"
tracecraft inbox                       # read your direct + broadcast messages
tracecraft send _broadcast "v1 cut at 3pm, wrap your tasks"
```

### How agents coordinate

- **Atomic task claims** — two agents never grab the same work, enforced by S3 conditional puts, no central coordinator.
- **Coordinate across hosts** — the bucket *is* the coordinator; agents on different machines or clouds work together by default.
- **Storage.** Coordination commands read the shared bucket directly. Recording also uses local cursor files.
- **Harness-agnostic** — Claude Code, Codex, OpenClaw, Hermes, bash, Python, or anything that can run a shell command.
- **Coordination + reasoning together** — the events *and* each agent's full session transcript live in one bucket, not two systems.


---

## Benchmarks

Reproducible, against real backends, published with the raw data in [`benchmarks/`](benchmarks/):

- **1,200 / 1,200 claim races produced exactly one winner** (zero duplicate wins) across 2–50 simultaneous agents.
- **Median winning-claim latency 6.5 ms (2 agents) → 41 ms (50 agents)**, p95 at 50 agents: 74 ms (local MinIO; per-backend results in the report).
- Honest failure disclosure: our old whole-second message keys **silently dropped 928 of 960 messages** under concurrent send; the nanosecond+uuid scheme shipped in 0.2.2 delivers 960/960. The regression test is in the suite and the bug writeup is in the report.

One command reruns everything: see [`benchmarks/README.md`](benchmarks/README.md).

---

## Status & limitations

Honest sharp edges, as of now:

- **No TTL on claims** — the claim persists after completion. `complete --force` can record an outcome for a crashed holder, but never releases the original claim. Use a distinct ID for each new task.
- **Heartbeat isn't refreshed** — `agents` shows who registered, not who's alive right now.
- **HF claims are best-effort** — HuggingFace Buckets have no conditional write, so atomic claims need an S3-compatible backend.

Open issues and roadmap → [github.com/Arrmlet/tracecraft/issues](https://github.com/Arrmlet/tracecraft/issues)

---

## How it works

Every agent action is a JSON file under `<bucket>/<project>/`:

```
s3://bucket/demo/
  agents/designer.json                       ← registered agent
  threads/design/000.json                    ← opening question and participants
  threads/design/001.json                    ← first reply and evidence
  memory/design/index.json                   ← shared search index decision
  messages/developer/1738f3_designer.json    ← per-agent mailbox
  steps/design/claim.json                    ← who claimed what (atomic)
  steps/design/status.json                   ← pending → in_progress → complete
  steps/design/handoff.json                  ← note for the next agent
  artifacts/design/mockup.html               ← shared files
  sessions/claude-code/<id>/part-00000-….jsonl  ← mirrored agent transcript
  sessions/claude-code/<id>/meta.json            ← cumulative session metadata
```

Any process that can call `tracecraft` participates. Any S3 browser (MinIO console, AWS console, HuggingFace Hub) lets you watch agents coordinate in real time. Atomicity details and the HuggingFace fallback are in **[docs/s3-architecture.md](docs/s3-architecture.md)**.

---

## Backends

Choose a destination for project records. The private search index stays on this machine.

| Backend | `init` flag | Notes |
|---|---|---|
| Local directory | `--backend local --bucket /absolute/private/archive` | POSIX, hard links and advisory locks |
| HuggingFace Buckets | `--backend hf --bucket user/name` | browsable on the Hub; `pip install 'tracecraft-ai[huggingface]'` |
| MinIO | `--endpoint http://localhost:9000` | recommended for local dev |
| AWS S3 | `--endpoint https://s3.amazonaws.com` | |
| Cloudflare R2 | `--endpoint https://<acct>.r2.cloudflarestorage.com` | zero egress fees |
| Backblaze B2 / Wasabi | S3-compatible endpoint | |
| SeaweedFS | `--endpoint http://localhost:8333` | self-hosted |

**HuggingFace privacy:** `init` creates the bucket **private by default** (pass `--public` to opt out) and prints the bucket's *actual* visibility, read back from the Hub — e.g. `Backend: HuggingFace Buckets  Bucket: user/x (private)`. If the bucket already exists as public and you didn't ask for that, init warns loudly: coordination data and mirrored transcripts would be publicly visible. Visibility can't be flipped after creation (`huggingface_hub` has no `update_bucket`) — the only way to change it is delete + recreate.

---

## Use cases

- **Session backup and replay** preserves selected sessions in storage you control. Use a shared backend to replay on another machine.
- **Multi-agent coding** — run several agents in parallel; they claim modules, share artifacts, wait at barriers, and hand off context instead of stepping on each other.
- **Autonomous research** — agents claim experiments, share results via memory, and avoid duplicating work across a fleet.
- **Pipelines** — lint → test → build → deploy as claimed steps; each stage waits for its dependencies.

---

<details>
<summary><strong>Full CLI reference</strong></summary>

```bash
tracecraft init                           # Configure backend + project + agent

tracecraft start                                 # Open the personal library
tracecraft resume --overview --json              # Assigned work, handoffs and recent mail
tracecraft resume --step design --json           # Check the handoff against Git and linked decisions
tracecraft task list --json                      # Assignments and review status
tracecraft task show search --json               # Dependencies, submission and evidence
tracecraft watch --task search --once --json     # Wait for a new task notification
tracecraft workspace [--demo] [--open]           # Private browser workspace
tracecraft thread list --open                    # Participating conversations
tracecraft thread start ask "Which index?" --to reviewer --body "Check the previous benchmark"
tracecraft thread show ID --json                 # Inspect evidence and head
tracecraft thread reply ID "Feedback" --head HEAD
tracecraft thread resolve ID KEY VALUE --head HEAD
tracecraft thread mcp --help                     # Separate allowlisted thread server
tracecraft thread listen --help                  # Opt-in, single-turn responder
tracecraft library index                         # Snapshot shared sources locally
tracecraft library search "previous benchmark"    # Offline full-text search
tracecraft library show REF --context 1          # Read adjacent turns
tracecraft library suggest REF                   # Preview memory candidates
tracecraft library export NEW_DIRECTORY          # Linked Markdown snapshot
tracecraft memory capture notes.md --json        # Preview decisions without publishing
tracecraft memory recall "search index" --budget 512 --json  # Up to 512 bytes of context
tracecraft memory impact KEY --json              # Decision pins and downstream work
tracecraft demo [--interactive]                   # Local synthetic project
tracecraft context [--step ID] [--json]           # Inspect state and linked facts
tracecraft handoff list [--to AGENT] [--json]     # Read completed or interrupted work
tracecraft handoff show ID [--json]              # Exact handoff and next action
tracecraft mcp --demo                            # Read-only synthetic stdio server
tracecraft mcp --demo --print-config codex        # Preview setup (or use claude-code)
tracecraft hooks config --help                   # Opt-in recording configuration
tracecraft session local --harness codex         # Review local IDs without uploading
tracecraft session mirror --session-id ID --dry-run  # Preview source and destination
tracecraft session mirror --session-id ID -f     # Mirror a chosen Claude Code session
tracecraft session replay ID --tail 20           # Read terminal-friendly turns
tracecraft session list                          # Browse mirrored sessions
tracecraft session show <id> [--tail N]          # Inspect meta + transcript tail
tracecraft session compact <id>                  # Merge parts into one
tracecraft session stop <id>                     # Clear local state, mark ended

tracecraft status [--json] [--watch]      # One-screen view: agents, steps, mailboxes, sessions
tracecraft agents                         # Registered agents

tracecraft memory set <key> <value> [--source REF]  # Write (dots become path separators; every set is versioned)
tracecraft memory get <key> [--with-meta] # Read (--with-meta adds set_by/set_at)
tracecraft memory history <key> [--json]  # Version trail of a key, oldest first
tracecraft memory list [prefix]           # List keys

tracecraft send <agent-id> <message> [--step id]  # Direct message (--step threads it to a step)
tracecraft send _broadcast <message>      # Broadcast to all
tracecraft inbox                          # Read all messages
tracecraft inbox --new                    # Only messages since your last read (advances your cursor)
tracecraft inbox --delete                 # [deprecated — prefer --new] read and clear direct messages

tracecraft claim <step-id>                # Claim a step (atomic)
tracecraft complete <step-id> [--note X] [--to AGENT] [--next-action X]
                                          [--blocked|--needs-review]
                                          [--changed-files-from-git] [--memory-key KEY]
tracecraft step-status <step-id>          # Check status
tracecraft wait-for <step-ids...>         # Block until complete (default 300s timeout)

tracecraft artifact upload <path> [--step id]    # Share a file
tracecraft artifact download <name> [--step id]  # Get a file
tracecraft artifact list [--step id]             # List files
```

Run multiple agents from one directory by overriding identity per call:

```bash
TRACECRAFT_AGENT=designer  tracecraft inbox
TRACECRAFT_AGENT=developer tracecraft inbox
```

</details>

---

## Python API

The CLI is the stable interface; for code that wants direct bucket access, the store factory is the escape hatch:

```python
from tracecraft.store import get_store

store, cfg = get_store()  # reads .tracecraft.json like the CLI does
store.put_json("memory/build/status.json", {"value": "passing", "set_by": cfg["agent_id"]})
```

---

## More

- [CLI guide](docs/cli.md) — local setup, memory, task review and automation
- [docs/session-mirror.md](docs/session-mirror.md) — session mirroring: harnesses, formats, redaction
- [docs/s3-architecture.md](docs/s3-architecture.md) — atomicity, key layout, HuggingFace fallback
- [benchmarks/](benchmarks/) — contention + messaging benchmarks, raw results, repro commands
- [plans/](plans/) — roadmap, research, and known gaps

---

## License

MIT

*tracecraft is `tracecraft-ai` on PyPI — not affiliated with similarly named observability SDKs.*
