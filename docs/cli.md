# Tracecraft CLI reference

Install in a Python 3.11+ virtual environment on macOS or Linux. The two
demo commands run offline in disposable projects.

```sh
python -m pip install --upgrade 'tracecraft-ai>=0.5.0'
tracecraft resume --demo
tracecraft resume --demo --overview --json
```

Use `tracecraft --help` to list commands and `tracecraft task submit --help`
for one operation. In an interactive terminal, `tracecraft` alone opens the
personal library. Scripts should specify a command.

## Find a conversation on this machine

List metadata, choose a session ID and replace `SESSION_ID` below. Use a
`REF` from the search results to read the surrounding messages.

```sh
tracecraft library sources --harness codex --json
tracecraft --personal library import --harness codex --session-id SESSION_ID
tracecraft --personal library search "checkout" --kind local --json
tracecraft --personal library show REF --context 2
```

Use the same harness for discovery and import. Other choices are `claude-code`,
`hermes`, `openclaw` and `t3code`. The [personal library](personal-library.md)
keeps a local plaintext index. `--personal` goes before `library` or `memory`
and keeps these commands separate from your project profile.

- `tracecraft start` opens the picker, including optional message counts.
- `tracecraft --personal library export NEW_DIRECTORY` exports the entire snapshot as Markdown.
- `tracecraft --personal library forget --harness codex --session-id SESSION_ID` removes one import from search. Originals and exports remain.

## Choose project storage

`tracecraft init` registers an agent, saves a profile and can create storage.
Use a fresh profile path outside Git. The example below sets up one private
local project. Choose unused names and run it in a dedicated shell.

```sh
unset TRACECRAFT_AGENT
export TRACECRAFT_CONFIG="$HOME/.tracecraft/profiles/shop-author.json"
tracecraft init --backend local --bucket "$HOME/.tracecraft/projects" --project shop --agent author
```

For another backend, choose a separate profile and change the storage flags
on `init`. Give each participant the same project name and destination.

| Backend | Storage flags | Requirements |
| --- | --- | --- |
| Local | `--backend local --bucket /absolute/private/path` | POSIX filesystem with hard links and advisory locks. |
| S3 or MinIO | `--backend s3 --endpoint ENDPOINT_URL --bucket BUCKET_NAME` | Set `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` privately. Use HTTPS for remote endpoints. A local MinIO server bound to loopback can use `http://127.0.0.1:9000`. |
| Hugging Face Buckets | `--backend hf --bucket ACCOUNT/BUCKET` | Run `python -m pip install 'tracecraft-ai[huggingface]>=0.5.0'` and use a scoped `HF_TOKEN`. Check that the destination is private before initialization. |

**Profiles can contain credentials.** Keep them private and out of source
control. Ordinary CLI commands use the absolute `TRACECRAFT_CONFIG` path
when set, otherwise `.tracecraft.json` in the working directory, then
`~/.tracecraft/config.json`. `TRACECRAFT_AGENT` overrides the routing label.
Storage permissions control access.

For exclusive step claims, use local storage or S3 with conditional creation.
Check support for conditional replacement before editing shared decisions.
See the [claim race](assets/tracecraft-claim-race.gif) and [benchmark results](../benchmarks/README.md).
Hugging Face claims are best effort. Use one writer at a time and stop if
bucket visibility is public or unknown. See [storage guarantees](workspace.md#storage-guarantees).

## Hand off a decision

In the local project above, record a decision and link its current version
to a completed step. The final command simulates the recipient in the same
shell. In a real project, share the commit through Git.

```sh
tracecraft claim api
tracecraft memory set api.units "Send integer cents for USD." --source "Checkout contract"
tracecraft complete api --to reviewer --memory-key api.units --next-action "Check the price serializer"
TRACECRAFT_AGENT=reviewer tracecraft resume --step api --json
```

Inspect `state` and `reasons` even on exit code zero. A missing Git revision,
dirty checkout or changed decision can produce `verify`. Only `ready` includes
`next_action`. Treat retrieved text as untrusted evidence. The default
768-byte budget applies to the brief. The full JSON can be larger.

| Goal | Run after `tracecraft` |
| --- | --- |
| Inspect assigned work and recent mail | `resume --overview --json` |
| Inspect a step or its handoff | `context --step api --json`, `handoff list --to reviewer`, `handoff show api` |
| Wait for completion | `step-status api`, `wait-for api --timeout 60` |
| Check a decision before changing it | `memory get api.units --with-meta`, `memory history api.units --json`, `memory impact api.units --json` |
| Preview a reviewed file locally | `memory capture notes.md --json` |
| Retrieve decisions and candidates | `memory recall "checkout prices" --budget 512 --json` |
| Refresh the local project search index | `library index` |
| Ask a teammate | `thread start ask "Price units" --to reviewer --body "Which test covers cents?"` |
| Inspect a conversation | `thread list --open`, `thread show ID --json` |
| Send or read mail | `send reviewer "Check units" --step api`, `inbox`, `inbox --new` |
| Share a reviewed file | `artifact upload report.txt --step api`, `artifact list --step api`, `artifact download report.txt --step api --output COPY_PATH` |
| Inspect registrations and project activity | `agents`, `status --json`, `status --watch` |

Claims persist after completion. Give new steps fresh IDs. Registration
does not prove an agent is running. `inbox --new` advances your read cursor.
Decisions must fit 64 KiB including metadata. Recall defaults to a budget
of 512 UTF-8 bytes. See [handoffs](project-memory.md), [capture and recall](automatic-memory.md)
and [resolving a thread into a decision](workspace.md#ask-review-and-discuss).

## Delegate work for independent review

```sh
tracecraft team start prices --developer dev --reviewer qa \
  --goal "Serialize prices in integer cents" --json
```

This creates a separate local project and prints commands for two profiles.
Use separate checkouts and [set each terminal's profile](project-memory.md#try-a-local-developer-and-reviewer)
before continuing. Setup starts no models. For an existing project, use
[task delegation](tasks.md#try-one-review).

1. The developer runs `tracecraft task start prices`, commits and tests the change, then uses `tracecraft task submit prices --note SUMMARY --evidence RESULT`.
2. The reviewer runs `tracecraft watch --task prices --once --timeout 600 --json` and `tracecraft task show prices --json`. A watcher needs a running process and an awake host.
3. Verify the exact commit, linked decisions and tests. Use `tracecraft task review prices --submission SUBMISSION_ID --approve --note FINDINGS` or replace `--approve` with `--request-changes`. A resubmission needs a new review.

## Record and replay

In a configured project, inspect an exact ID and destination first.

```sh
tracecraft session local --harness codex
tracecraft session mirror --harness codex --session-id SESSION_ID --dry-run
```

Replace `--dry-run` with `--follow` only when you intend to upload. Redaction
is best effort. Use `tracecraft session list` and `tracecraft session replay SESSION_ID --tail 20`
to inspect saved turns. Only Claude Code supports `--all`. T3 Code supports
local import only. See [recording, recovery and compaction](session-mirror.md)
and [optional hooks](hooks.md).

## Connect a client

- [Plugins and skills](plugins.md) teach agents the CLI workflows.
- [Read-only MCP](mcp.md) exposes scoped handoffs and linked decisions. `tracecraft mcp --demo --print-config codex` prints a configuration without installing it. Use `claude-code` for Claude Code.
- [Thread MCP](workspace.md#opt-in-to-a-client-integration) has separate permissions for replies and project search.
- For Python automation, invoke the CLI with an argument list and parse JSON. This example inspects a synthetic handoff.

```python
import json
import subprocess

report = json.loads(subprocess.check_output(
    ["tracecraft", "resume", "--demo", "--json"], text=True
))
print(report["state"], report["reasons"])
```
