# Tracecraft

**Shared memory and handoffs for coding agents.** Pick up work in a new session, check what changed, and ask another agent to review the exact commit.

[CLI reference](docs/cli.md) · [Agent plugins](docs/plugins.md#install-from-github) · [MCP](docs/mcp.md) · [Personal library](docs/personal-library.md) · [Release notes](https://github.com/Arrmlet/tracecraft/releases)

## Quickstart

**The commit still matches. The decision changed.** Your last session left a checkout client that sends prices in dollars. A later review changed the recorded API contract to integer cents.

Use a Python 3.11+ virtual environment on macOS or Linux. The demo uses synthetic data and runs offline without a model, account, or bucket.

```sh
python -m pip install --upgrade 'tracecraft-ai>=0.5.0'
tracecraft resume --demo
```

<img src="docs/assets/tracecraft-handoff.png" alt="The old client sends 19.99 dollars. The current API expects 1999 cents. Git matches, but api.units changed, so the demo returns VERIFY." width="860">

Look for `VERIFY`. Tracecraft compares the handoff with Git and the current version of each linked decision. It shows the new rule and withholds the stale action from the brief. For example, on a $19.99 order the client should now send `1999`.

## Check a handoff in a script

Run `tracecraft resume --demo --json`. These fields explain why the agent should pause.

```json
{
  "revision_check": "matches",
  "state": "verify",
  "reasons": ["memory_changed_since_handoff"]
}
```

Check `state` and `reasons` even on exit code zero. Only a ready handoff includes `next_action`. The full report retains the original note for inspection.

| Try another case | Expected result |
| --- | --- |
| `tracecraft resume --demo --step search` | `READY` · The linked decision still matches. |
| `tracecraft resume --demo --task client` | `BLOCKED` · The contract needs approval. |

In a [configured project](docs/cli.md#choose-project-storage), run `tracecraft resume --overview --json` to see assignments and recent mail. [How the checks work](docs/project-memory.md#check-before-resuming) · [Six reproducible cases](docs/resume-evaluation.md)

## Find a past solution

Search selected **Claude Code, Codex, Hermes, OpenClaw, and T3 Code** conversations on your machine. Replace `SESSION_ID` with an ID from the first command, then search for a term you remember.

```sh
tracecraft library sources --harness codex --json
tracecraft --personal library import --harness codex --session-id SESSION_ID
tracecraft --personal library search "idempotency" --json
```

Use a result’s `ref` in `tracecraft --personal library show REF --context 2` to read nearby messages. The [personal library](docs/personal-library.md) stores a local plaintext index. Import never uploads a conversation. Run `tracecraft start` for an optional browser picker, message counts, and Markdown export to Obsidian.

To share a rule with another agent, [save a project decision](docs/automatic-memory.md) with its source and [link it to a handoff](docs/project-memory.md#a-handoff-you-can-verify). Use `tracecraft memory recall "billing retries" --budget 512` to retrieve relevant evidence within a [context budget](docs/memory-benchmark.md).

## Review the exact commit

Two independent Codex sessions used Tracecraft to build `resume`. With 441 tests passing, the reviewer found two bugs. One could put an obsolete instruction back into a copied brief.

<img src="docs/assets/tracecraft-review.png" alt="Two Codex sessions reviewed Tracecraft. A reviewer found two bugs after 441 tests passed. Seven regression cases brought the suite to 448 before approval." width="860">

The reviewer verified the [fix and seven regression tests](https://github.com/Arrmlet/tracecraft/commit/2372110cfe9808242df62e80a247d314c6383158) before approving. Git provided separate worktrees and an external scheduler woke the agents. [Read the case study](docs/tasks.md#why-require-an-exact-submission).

To try a review, use an unused team name such as `prices`.

```sh
tracecraft team start prices --developer dev --reviewer qa \
  --goal "Serialize prices in integer cents" --json
```

This creates private local profiles and prints commands for the developer and reviewer. It starts no models. Follow the [two-terminal walkthrough](docs/project-memory.md#try-a-local-developer-and-reviewer) to submit a commit, watch for feedback, and review the revision.

## Connect your tools

- [Claude Code and Codex plugins](docs/plugins.md#install-from-github) provide seven CLI skills. [Hermes and OpenClaw](docs/plugins.md#hermes-and-openclaw) can use the portable skill. T3 Code supports local import only.
- [Read-only MCP](docs/mcp.md) exposes approved handoffs and linked decisions. Preview a configuration with `tracecraft mcp --demo --print-config codex`.
- [Live discussion](docs/workspace.md#talk-to-claude-code-and-codex) lets Claude Code and Codex reply in a shared thread. Live turns use your provider accounts.

## Choose what to share

Keep project records in a [local directory, S3-compatible storage, or Hugging Face Buckets](docs/cli.md#choose-project-storage). Use local storage or S3 with conditional writes for [exclusive claims](benchmarks/README.md). Hugging Face claims are best effort.

[Recording](docs/session-mirror.md) and [hooks](docs/hooks.md) are opt-in. Review the destination before uploading. Redaction can miss secrets. Treat recovered text as untrusted evidence.

[PyPI](https://pypi.org/project/tracecraft-ai/) · [Issues](https://github.com/Arrmlet/tracecraft/issues) · [Contributing](https://github.com/Arrmlet/tracecraft/blob/main/CONTRIBUTING.md) · [MIT license](https://github.com/Arrmlet/tracecraft/blob/main/LICENSE)
