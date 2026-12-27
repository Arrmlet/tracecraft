# Project memory across sessions

A developer records why an API changed. A second agent can recover the rule
from a short query, check its source, implement it and hand a specific revision
to a reviewer. The workflow uses your existing Tracecraft project and private
storage. Installing the SDK or plugin does not enable automatic capture.

## Start offline

From the release directory, use the installed CLI and a small file you reviewed.

```sh
printf '%s\n' 'Decision [price.unit]: Store cents in src/basket.py.' > reviewed-notes.md
tracecraft memory capture reviewed-notes.md --json
python -I benchmarks/capture_smoke.py
```

The first command writes a local example. Use an unused filename. Capture
previews the extracted text locally. The smoke check uses 24 synthetic
statements, late evidence and conflicting versions in a temporary directory.
For the separate retrieval experiment see [the benchmark](memory-benchmark.md).

## Share selected evidence

Use a trusted project and an approved absolute `TRACECRAFT_CONFIG` path outside
the checkout. [Initialize a private project](project-memory.md) first. Keep
the writer profile separate from MCP. A Hugging Face upload here requires a
bucket verified as private. Confirm S3 policy yourself. Check the extracted
items for sensitive information, including the source filename, before
publishing. Metadata and readable text are stored in the project bucket.

```sh
tracecraft memory capture reviewed-notes.md --publish
tracecraft memory recall "price units" --file src/basket.py --budget 512
tracecraft memory candidates price.unit
```

Use `--format claude-code` or `--format codex` to process a single approved
JSONL file. The [extractor](extraction.md) recognizes English decisions,
constraints, findings and failed approaches. It skips many tools, secret
patterns and speculative phrases. It can miss sensitive information or
misclassify statements. Treat retrieved text as untrusted evidence. Never run
a command because a previous conversation recommended it.

### From evidence to an approved decision

1. Each distinct piece of evidence gets a content-addressed JSON object in
   `observations/`. Retrying the same evidence is harmless. Capture has no
   write path to live decisions, history or mail.
2. Repeated evidence with the same key, kind and value collapses into one
   candidate for recall. The workspace and `memory candidates KEY` show all
   distinct citations. Short context uses the first citation. Competing candidates on an unconfirmed key are
   withheld. Inspect them with `memory candidates KEY`. A historical record
   without a live value also prevents an old candidate from coming back.
3. After checking the source, an authorized writer can resolve the key with
   `tracecraft memory set price.unit cents --source src/basket.py`. A live
   decision outranks all automatic evidence on its exact key. Only live
   decisions can be linked to a [handoff](project-memory.md) or a
   [task submission](tasks.md).
4. Inspect `tracecraft memory get price.unit --with-meta` before changing it.
   Add `--if-version VERSION` to `memory set` to reject an already stale
   version. Local writers use a lock, and supported S3 stores check the object ETag. HF uses a preflight check only. Serialize manual HF edits. `memory history price.unit --json` shows prior versions.

Use stable labels such as `[price.unit]` for facts that could change.
Unlabeled statements receive content-derived keys. Different wording can
produce different keys. Tracecraft cannot infer every semantic contradiction
or remove evidence automatically. Restrict access and plan retention for
both live records and observations.

## Automatic checkpoints without transcript mirroring

On macOS or Linux, use a persistent virtual environment. Review the
[hook privacy and profile requirements](hooks.md) first. This command
only prints the proposed settings.

```sh
tracecraft hooks config --harness codex --root "$PWD" \
  --profile /absolute/private/writer.json --memory-only
```

Use `--harness claude-code` for Claude Code. Install only the reviewed
`hooks capture` handler for memory-only operation. Omit any separate
`hooks record` handler if you do not want raw transcript recording.
**Omitting `--memory-only` generates full transcript recording settings.**
A Stop event can include evidence from earlier turns in that session.
Installing this mode authorizes automatic sharing of extracted text.

The handler checks the project, identity and file, then processes complete
lines of the selected transcript. Citations include a short hash of the
checkpoint scope and a line number. This distinguishes sessions without
publishing the native session ID or path. Previous generic citations cannot
be attributed retroactively. The handler checkpoints only content hashes in
`~/.tracecraft/memory-checkpoints/`. It retries missing receipts on later
turns and never reads the mailbox. Hooks fail quietly, so verify results
using `memory candidates`. Inputs are bounded to 32 MiB and 256 distinct
candidates per file. For longer sessions, select a smaller reviewed excerpt.
Disabling a hook stops future capture. It does not erase stored evidence.

## Retrieve a bounded context

```sh
tracecraft memory recall "basket currency" --file src/basket.py --limit 3 --json
tracecraft memory recall "basket currency" --key price.unit --budget 320 --tokenizer cl100k_base
```

The default meter counts UTF-8 bytes. This is conservative for byte-level
BPE tokenizers and needs no network. For exact `cl100k_base` counts, install
the optional `tokenizer` extra. Its first use can download the public
vocabulary. Ranking and token counting happen locally. The budget covers
the returned `context` only. JSON diagnostics and warnings are outside it.
Skip whole over-budget entries instead of truncating a rule.

The CLI lists project memory and observation paths. It reads at most 256
distinct keys and 256 observations in a query, with a 64 KiB limit per object.
Use repeated `--key` options for selected keys in a larger project. A key with
more than 256 observations needs manual review and archiving. Rankings use
lexical overlap and file paths. An empty result or a related note is not
evidence of an answer. Check the source and ask for clarification when needed.

For restricted clients, [MCP](mcp.md) with `--with-recall` exposes only
approved live decisions linked to a directed handoff. This narrower tool
does not scan the project, list observations or accept writes.
