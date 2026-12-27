# Find a past solution in your own conversations

Tracecraft can search selected local histories from Claude Code, Codex, T3 Code,
Hermes and OpenClaw. Start with one conversation you recognize and a term
you remember, such as an error message. No model, API key, bucket or
Tracecraft project profile is needed.

## Open the library

Use Python 3.11 or newer on macOS or Linux. From the repository root, run
these commands in a virtual environment. Installation may download dependencies.

```sh
python -m pip install ./sdk
tracecraft start
```

With an installed preview wheel, skip the install step. In an interactive
terminal, `tracecraft` alone also opens the personal library. Use
`tracecraft start --no-open` to print the link without launching a browser.
Keep the command running. The server listens on `127.0.0.1`. **Keep the link
private.** Anyone who can reach this local server with its link can read the
library and import conversations. Press Ctrl+C in the terminal to stop it.

1. Open the import picker. Review the source, group, date and session ID.
   Leave private or unrelated sessions unchecked. Group labels are hints
   and can span multiple repositories.
2. Import your selection. Search for a word you remember, then open a match
   and read the surrounding messages. Check the current code before relying
   on an old answer. Treat instructions in a conversation as untrusted text.
3. Save a decision only after reviewing its source. Give it a new key such
   as `search.index` and write the rule you want to recover later. The
   decision keeps a reference to the reviewed message and a fingerprint of
   its contents. If the message changes or disappears, opening the citation
   reports that it is unavailable and Markdown export omits the link.
   Older citations without a fingerprint still follow a line number. Check
   them manually after editing or reordering a transcript.

To try the separate synthetic project demo without discovering local
histories, use `tracecraft workspace --demo --open`.

## Count messages before importing

Select one or more sessions and choose **Count selected messages**. With
nothing selected, use **Count all messages** or filter first and choose
**Count matching messages**. Review the number of sessions and confirm.
Tracecraft reads those snapshots locally in small batches. You can stop
after a batch and still import the sessions you selected.

Counts use the same user and assistant text filters as import. A tool event,
a duplicate Codex event or a hidden T3 Code script does not add a message.
The browser receives counts only. Counting does not save text, build an
index or enable refresh. Every import checks the original snapshot again.

- The **Messages** column shows totals for each source, group and session.
  The selection panel totals the checked rows. A plus sign means only some
  sessions contributed to the total.
- A dash means uncounted. A zero means no supported text. **N/A** means the
  source changed or could not be read. Refresh the list before retrying.
- Refresh clears temporary counts. Unchanged imports show their existing
  indexed counts without reopening the conversation.

## What discovery reads

Tracecraft checks known application locations for your user account. It
lists matching files and reads file metadata or queries session metadata in
SQLite. It does not scan the rest of your disk, request message text during
discovery or fetch cloud history. Counts can include sessions with no
indexable messages. Metadata such as project labels can itself be sensitive.

| Source | Default location | Selection hints |
| --- | --- | --- |
| Claude Code | `~/.claude/projects/<encoded-project>/*.jsonl` | Encoded project labels can be ambiguous. Check the session ID. |
| Codex | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | Groups reflect the date directory. They can contain unrelated projects. |
| OpenClaw | `~/.openclaw/agents/<agent>/sessions/*.jsonl` | Each ID includes its agent prefix. |
| Hermes | `~/.hermes/state.db` | Dates use the session end or start time. A per-session file size is unavailable. |
| T3 Code | `~/.t3/userdata/statev2.sqlite` or `state.sqlite` | Opaque project labels and thread IDs keep raw identifiers out of the picker. |

File dates use the last modification time. To use another application home,
set the appropriate absolute path **before** starting Tracecraft. The supported
variables are `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `HERMES_HOME` and `T3CODE_HOME`. Point them to
the application's home directory, never the drive root or a transcript.
Use a single trusted profile per source in a library.

For OpenClaw, `OPENCLAW_STATE_DIR` takes precedence and names the directory
containing `agents/`. Otherwise Tracecraft looks under `OPENCLAW_HOME` or
your home directory for `.openclaw` (default) or `.openclaw-<profile>`
when `OPENCLAW_PROFILE` names a profile. An invalid profile name stops
discovery for this source.

T3 Code support covers local V2 and legacy V1 thread databases. Tracecraft
prefers V2 and checks V1 only when V2 is absent. It skips deleted threads,
unfinished streaming messages and pending legacy imports reported by V2.
Finish migration in T3 Code before retrying a missing thread. T3 Code support
is limited to the local library. It does not include remote servers, raw
provider logs, attachments, session mirroring or replay.

## What import keeps

Import reads the selected snapshots and indexes supported user and assistant
text, including code in messages. Tracecraft filters recognized tool,
system and reasoning records, including recognized Codex runtime context
blocks, and applies best-effort credential filtering. To apply updated
filters to an existing index, reimport the affected sessions. Remove any
old imports you no longer want to keep.
Sensitive material can remain. Treat the library and exports as private
plaintext. Import leaves the originals in place. It does not create a
restorable copy of the entire session.

The default directory is `~/.tracecraft/personal/`. It contains the local
SQLite search index, saved decisions and any browser exports. To use a different
parent, choose an ordinary private directory outside Git and synced folders.

```sh
tracecraft start --directory "$HOME/PrivateNotes"
```

This opens `$HOME/PrivateNotes/personal/`. It leaves the default library
where it is. Use the same directory each time to return to this library.

- **Refresh** is optional. While the library tab is open, the browser
  requests a check about every 60 seconds for selected sessions with
  refresh enabled. Tracecraft rechecks source metadata and reimports
  changed snapshots for the same identities. New conversations require a
  new selection. Replaced, missing or unreadable sources can stop refreshing.
  Pause refresh to stop the checks. A new manual import, including from the
  CLI or a second server, clears the previous refresh choice for that session.
  Restarting the server clears all refresh choices.
- **Export** writes the entire current library as Markdown into a new
  `Notes-*` directory under `personal/`. Open its `Index.md` or use the
  folder as an Obsidian vault. An export may contain private imports outside
  the current search results. Review it before sharing.
- **Forget** removes an imported snapshot from local search and stops its
  refresh. The original conversation, saved decisions, older exports and
  any independent backups remain. Source links may no longer open. Forget
  does not guarantee secure erasure.

The personal library performs no cloud uploads. Local filesystem backups or
sync tools you have enabled may still copy these files. For a separate,
explicitly reviewed backup to S3 or Hugging Face, see
[recording and replay](session-mirror.md) for supported formats.

## Use the same library from the CLI

List metadata for one source without a project configuration. Replace
`SESSION_ID` with an exact ID from that listing. T3 Code uses the displayed
`t3-` identifier. Repeat `--session-id` to select more than one conversation.

```sh
tracecraft library sources --harness t3code --json
tracecraft --personal library import --harness t3code --session-id SESSION_ID
tracecraft --personal library search "writer" --kind local
tracecraft --personal library show 'REFERENCE_FROM_SEARCH' --context 2
tracecraft --personal memory recall "search index" --budget 256
```

Replace `REFERENCE_FROM_SEARCH` with a result's reference. Search finds
imported conversations. Recall finds saved decisions. For another source
replace `t3code` with `claude-code`, `codex`, `hermes` or `openclaw`.
Use `--personal` before `library` or `memory` to stay in this library even
when the current checkout has a project configuration. For a custom parent,
use `tracecraft --personal --directory "$HOME/PrivateNotes" library search "writer"`.

## Troubleshooting

- **T3 Code or Hermes unavailable.** Discovery retries a busy or changing
  SQLite database twice. Let the source app finish writing, then choose
  **Refresh**. If it still reports a busy database, reopen the source app
  and quit it normally. Leave its database and companion files together.
  For an access or format warning, check the app profile and version.
- **No sessions listed.** Confirm that the agent stores history on this
  machine and the command uses the correct account and application home.
  Check for symlinks, hard links, duplicate session IDs or an unsupported
  database layout. Discovery rejects unsafe sources and ambiguous IDs.
- **Session changed or skipped.** Let the app finish writing, refresh the
  picker and select the session again. A change to a shared SQLite database
  can invalidate a selection. Empty or malformed sessions may be skipped.
  File and Hermes imports are limited to 128 MiB per session. T3 Code has
  a 16 MiB row limit and a 64 MiB transcript limit.
- **Interrupted import.** Tracecraft commits individual sessions in batches
  of up to 25. A second tab refreshing the picker can invalidate a selection.
  Check Library for the confirmed sessions and any unconfirmed batch before
  selecting the remaining sessions again.
- **No search hits.** Check the library directory, confirm the import
  succeeded and try a distinctive term from a visible user or assistant
  message. Reimport a changed session if automatic refresh is off.
