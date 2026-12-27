# Recording and replay

Use a private bucket. A transcript can contain source code, messages, shell output and credentials. Default redaction catches a subset of common token patterns. It cannot detect arbitrary secrets or proprietary text. The metadata includes your source path, project path when available and agent label. Check your storage permissions and review the source before sharing it.

## Start with the right session

List local sessions and preview an exact ID. Neither command contacts storage. Replace `SESSION_ID` with an ID from the first command.

```bash
tracecraft session local --harness codex
tracecraft session mirror --harness codex --session-id SESSION_ID --dry-run
```

The preview reads the selected Tracecraft config and prints the source path, chosen session, target, and redaction setting. Endpoint user info, paths and query strings are omitted. It does not check bucket permissions, storage consistency or the content of the recording. Verify the actual target configuration before uploading. A command run with `--cwd` still uses the config selected in the **current shell directory**, unless `TRACECRAFT_CONFIG` pins an absolute config path.

```bash
# Upload complete records once
tracecraft session mirror --harness codex --session-id SESSION_ID

# Continue tailing that exact session every five seconds
tracecraft session mirror --harness codex --session-id SESSION_ID --follow --interval 5
```

### Supported sources

| Harness | Local source | Selection |
|---|---|---|
| `claude-code` | `~/.claude/projects/<encoded-cwd>/<id>.jsonl` | Defaults to the most recently modified session in the project's encoded directory. Pass `--cwd` to specify the project. |
| `codex` | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | Exact rollout session ID required. |
| `openclaw` | `<state>/agents/<agentId>/sessions/<id>.jsonl` | Exact `<agentId>__<id>` required. State resolves from `OPENCLAW_STATE_DIR`, `OPENCLAW_HOME` or `~/.openclaw`. |
| `hermes` | `$HERMES_HOME/state.db` or `~/.hermes/state.db` | Exact session ID required. The adapter reads the SQLite database in read-only mode and emits JSONL records. |

Codex, OpenClaw and Hermes discovery can span multiple projects. The CLI rejects automatic selection and `--all` for those harnesses. `--cwd` cannot constrain their discovery. Select the exact ID you intend to upload. For Claude Code, the encoded directory can also be ambiguous when paths differ only in punctuation. Prefer explicit IDs for automation.

```bash
# Claude Code only. Preview before following every session in this directory.
tracecraft session mirror --cwd /path/to/project --all --dry-run
tracecraft session mirror --cwd /path/to/project --all
```

`--all` implies `--follow`, rejects `--session-id` and discovers new sessions on each cycle. A dry run only lists the sessions that exist now. Ctrl-C stops the current follower and stamps ended recordings. Exiting the follower before another flush may leave the newest records local. Re-run a one-shot mirror after the source is finished.

The default `--min-bytes 1` flushes any nonempty batch. File-backed harnesses hold an unterminated final line until the terminating newline arrives. This keeps split tokens together for redaction. For Hermes the threshold applies to serialized bytes, while the cursor advances in database row IDs. The receipt counts sessions checked and parts uploaded during this invocation. It makes no claim about unrecorded local work.

## Read a recording

```bash
tracecraft session list --limit 20
tracecraft session show SESSION_ID
tracecraft session show SESSION_ID --tail 5
tracecraft session replay SESSION_ID --tail 20
tracecraft session replay SESSION_ID --tools
tracecraft session replay --file ./synthetic.jsonl --tail 20
```

Use full IDs from `list`. Pass `--harness NAME` to disambiguate IDs shared by multiple harnesses. `show` prints metadata and checks the presence of committed parts. Its optional tail prints raw records with terminal controls escaped. `replay` shows timestamps, roles and text when recognizable. Use `--tools` to expand recognized tool arguments and results. The formatter is best effort and does not filter sensitive text. Treat all transcript text as untrusted data. Local file replay runs offline and reads the source as supplied, without redacting it.

When metadata names a missing part or shows a cursor gap, replay and compaction stop with an explicit error. A size mismatch also stops downloaded playback. Restore the affected object from bucket history or recover the original local transcript before proceeding. Keep the source intact until you have checked recovery on another client.

## Moving a recording and upgrading from v0.2.5

Local checkpoints under `~/.tracecraft/mirror-state/` identify the backend, endpoint, bucket, project, harness and full session ID by digests. The old ID-only cursor cannot establish a destination. An existing compatible recording resumes at its last committed cursor. An empty destination with a previous or legacy checkpoint requires confirmation.

```bash
tracecraft session mirror --harness codex --session-id SESSION_ID --dry-run
# After checking the target, explicitly permit a copy from the beginning.
tracecraft session mirror --harness codex --session-id SESSION_ID --allow-new-destination
```

File-backed sessions must be append-only. Tracecraft stores a local check of the file identity and samples from the beginning and end of the committed prefix. A missing or mismatched checkpoint can require a one-time download of all committed parts to compare them with the local source after redaction. If the contents disagree or the Claude Code project changed, choose a fresh private destination. Changes confined to the middle of a large file can escape sampling. Avoid editing a transcript in place.

If a legacy recording ends inside a JSONL line, Tracecraft refuses to append. Joining two separately filtered fragments could expose a credential. Keep the original transcript, choose a fresh private project, then use the commands above to record it from the beginning. The old recording stays unchanged.

A checkpoint is a local convenience. Deleting it removes that destination reminder. A fresh machine cannot know where a transcript was previously mirrored. When a recording already exists in storage, Tracecraft checks its identity and source path, and derives the cursor from the manifest to avoid repeating earlier records. An old compacted Hermes recording may have no recoverable row ID. In that case, retain it as an archive and choose a separate destination for a fresh copy.

## Storage and maintenance

Each project contains `sessions/<harness>/<session-id>/meta.json` and numbered `part-00000-<uuid8>.jsonl` objects. A part is uploaded before its entry is committed to metadata. A crash can leave unreferenced objects. The reader warns and excludes them from playback. Verify the local source and re-run the mirror to commit any pending records. Orphan objects still contain data and count towards storage and retention.

Use one writer per session. On POSIX, mirror, stop and compact share a lock when using the same local state directory. There is no distributed transaction across objects. Pause live followers and recording hooks before maintenance.

```bash
tracecraft session compact SESSION_ID --keep-tail 1
tracecraft session stop SESSION_ID
```

`compact` combines committed parts in order. It uploads the merged part and rewrites metadata before deleting the originals. Optional `--keep-tail N` leaves the newest N objects untouched. `stop` clears the local checkpoint for the selected destination and stamps the recording ended. It does not stop a running process or delete the remote recording. Stop a live foreground follower with Ctrl-C.

## Redaction limits

The default filters cover common AWS, Anthropic, OpenAI, Hugging Face, GitHub, Slack and bearer token patterns. Counts are recorded in `meta.json`. `--no-redact` skips this protection for manual uploads. The filters apply to uploaded transcript chunks only. Messages, shared memory, artifacts and handoff text have their own exposure risks.
