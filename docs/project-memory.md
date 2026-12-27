# Resume work in a second agent

Use a private test project with Tracecraft 0.5.0. The CLI requires Python 3.11 or later. Try `tracecraft demo` offline first. The demo uses exclusive file creation in a temporary directory and synthetic revisions. No agent model, Git checkout or bucket is needed.

## A handoff you can verify

For an S3-compatible service, set `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` outside the shell history. Choose a fresh bucket and project namespace. The project name is shared by both clients. If you already have a test project, skip initialization. Initialization stores credentials and can create a bucket and register an agent.

```sh
tracecraft init --endpoint http://localhost:9000 --bucket tracecraft-test \
  --project shop --agent author
```

The first agent records a decision with an evidence pointer and completes the claimed step.

```sh
tracecraft claim api
tracecraft memory set api.units dollars --source docs/draft.md
tracecraft complete api --to reviewer --note "API work is finished" \
  --next-action "Verify the checkout client against the current contract" \
  --memory-key api.units
```

A maintainer then corrects the decision. The CLI accepts the source as a label. Only the user or agent can verify the document itself.

```sh
TRACECRAFT_AGENT=maintainer tracecraft memory set api.units cents --source contract.json
```

Use a separate client configured for the same bucket and project, or simulate it in a second shell with the agent override below. Keep repository and credentials separate if the clients have different permissions.

```sh
export TRACECRAFT_AGENT=reviewer
tracecraft handoff list --to reviewer
tracecraft handoff show api
tracecraft context --step api --json
tracecraft memory history api.units --json
```

The API step should be complete. The current value should be cents with `changed_since_handoff`. Compare the live record to the current code and rerun relevant checks. After confirming the next task with the user, claim a **new** step.

```sh
tracecraft claim check-client
```

A second client racing for `check-client` on a backend supporting conditional creation will receive a nonzero status if it loses. On HF, serialize claims outside Tracecraft. Sending an inbox message is a separate optional action. All handoff and context reads preserve the inbox cursor.

## Reading the result

- `tracecraft context` lists steps, including work in progress. `handoff list` focuses on recorded handoffs and incomplete outcomes. Use `--to AGENT` to filter and `--json` for scripts. Page in step ID order with `--limit 20` and `--after ID`. The limit applies to candidate steps before recipient filtering. Check `next_after` even on an empty filtered page. The CLI lists keys under the steps prefix before fetching the page.
- `context --step ID` and `handoff show ID` read one step and resolve its linked live facts. A missing step returns exit code 1. A partial record returns the available state plus warnings. A claim without a status still represents work in progress. A blocked or review outcome requires intervention.
- `revision_check` is `matches` only for two clean checkouts at the same Git revision. A different revision gives `changed`. At the same commit, uncommitted work on either side gives `dirty`. Older records or missing Git can yield `unknown`. Even a match gives no assurance that tests passed.
- New completions retain the v2 layout. An operation ID pairs the status with the handoff. A missing or mismatched handoff suppresses its instructions. New status records also identify the intended recipient so a failed second write can appear in their filtered list. Legacy partial records may be visible only without a recipient filter.
- Repeat `--memory-key` up to eight times. The handoff retains fingerprints of the exact linked records. An update, even to the same text, can change the version. A missing or malformed record has its own state. A digest detects differences and cannot prove writer identity.
- `memory get KEY --with-meta` shows the stored live value, source, time, writer label and available Git metadata. `memory history KEY --json` marks snapshots matching the live record. Writer clocks can differ. A failed write can leave history ahead of the live object. Live updates are last-write-wins, and repeated writes have separate snapshots.
- New decisions must fit 64 KiB of JSON including the key, escaped text and metadata. Store large material separately and cite it with `--source`. Use `memory set` with a shorter value to replace a legacy record of up to 1 MiB.
- `memory list api` now matches `api` and its dotted descendants, excluding `apiv2`. The history namespace and empty key segments are reserved. Updating a value retains previous versions. Treat removal and retention as storage-level operations.

## Sharing and permissions

Keep private notes, credentials and raw transcripts out of shared decisions. Session redaction does not sanitize memory, handoffs, source labels or messages. Git metadata is included automatically when available. `--changed-files-from-git` additionally stores tracked paths changed against HEAD. A handoff does not transfer an uncommitted working tree.

Ordinary CLI calls prefer an explicit absolute `TRACECRAFT_CONFIG` path, then a working-directory `.tracecraft.json`, then `~/.tracecraft/config.json`. A configured explicit path is binding, including during initialization. Within a checkout, initialization verifies that Git ignores the destination and refuses tracked config files. Check a repository-local configuration before trusting it. `TRACECRAFT_AGENT` changes the writer label. Use storage permissions for authorization. See [plugins](plugins.md), the [read-only MCP server](mcp.md) and [optional recording](hooks.md).
