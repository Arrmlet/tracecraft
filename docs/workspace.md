# Tracecraft conversations and memory

To search your own chat history on this computer, run `tracecraft start`.
The [personal library](personal-library.md) opens a local import picker and
keeps its index separate from the project workspace described below.

Run `tracecraft workspace --demo --open` on macOS or Linux to try a disposable
project. The demo uses synthetic messages, a historical session and two
decisions. Open the September citation, review the proposed search decision
and try **Memory → api.units → Check impact**. Closing the server removes the
demo data. This mode never reads your profiles or agent history.

## Resume a handoff or assignment

Choose **Resume** in the sidebar. Pick a step or task directed to the current
agent. The demo has three examples. Step `api` needs verification because its
currency decision changed. Step `search` has a current proposal. Task `client`
is waiting for approval of `contract`. Expand the revision or decision to
inspect the evidence.

**Copy brief** copies only the displayed brief. Review its contents before
sharing them. Nothing is sent to another agent and the selection stays
unclaimed. The workspace checks the checkout where the server started.
Use the [CLI](project-memory.md#check-before-resuming) for an explicit
successor or recording check and for a different byte budget.

## Track a team

Choose **Team** to inspect project tasks across all roles. The list shows the
approval count, status, dependencies and next agent. In the demo, expand
`client` to see why `contract` blocks it. A submitted task includes the
submission ID, recorded commit, local checkout check, note, evidence and any
review feedback. Use **Refresh** after a handoff. Opening a stale row asks
you to refresh before inspecting it.

This view reads the project task history on demand. It does not run reviewers
or make decisions. Keep the workspace link private. For a new private project
see [local team setup](tasks.md#start-a-local-team). For notifications leave
`tracecraft watch` running in the appropriate role's terminal.

## Talk to Claude Code and Codex

Install both CLIs on your PATH. From a trusted terminal, confirm that
`claude auth status` reports a Claude.ai login and `codex login status`
reports ChatGPT. The live runner checks these logins before each turn.
It does not ask for keys or forward API keys from your shell.

```sh
tracecraft workspace --local-dir "$HOME/.tracecraft/conversations" --live --open
```

Choose **Ask Claude Code + Codex**, enter a question, pick the first speaker
and choose one to six turns. **Start live discussion** launches the first CLI.
Each completed reply appears in the thread and goes to the next speaker.
Try asking which database an agent should recall if you chose Postgres six
months ago and switched to SQLite for the desktop app yesterday.

- Each CLI starts in a temporary directory with tool restrictions. Tracecraft
  sends the subject, mode, owner, authors, messages and evidence labels on
  stdin. It does not fetch cited files or attach private sessions. Review
  the whole thread before starting. Provider usage and data policies apply.
- Only one exchange can run per local project across workspace servers.
  Use **Stop** in the workspace that started it, even during an index update.
  This cancels the current process and keeps finished replies. It cannot
  recall a request already sent. Post your own reply, then choose **Continue**
  to send the updated thread. A changed thread, failed login, invalid answer
  or 150-second response timeout interrupts the run without automatic retries.
- **Save decision** is a separate owner action. Discussion alone does not
  publish a memory. A live reply label records which CLI supplied the message.
  As with other thread data, trust depends on who can write to storage.
- Keep the private link local. Anyone who can use it can spend account
  allowances. Close the server with Ctrl+C. Launch it again with the same
  directory to reopen saved plaintext conversations. Closing a browser tab
  leaves the server running.

This command uses the local identity `you` without loading a Tracecraft
profile. For an existing private local profile, use `tracecraft workspace
--live --open` and invite both `claude` and `codex` as separate participants
in a thread you own. Live controls are disabled by default and unavailable
in the synthetic demo and in S3 or Hugging Face workspaces.

## Start a private local project

Use a new config path for this example. Initialization registers an identity,
writes a private config and can update .gitignore. For an existing project,
use its trusted profile instead of initializing it again.

```sh
export TRACECRAFT_CONFIG="$HOME/.tracecraft/shop-alex.json"
tracecraft init --backend local --bucket "$HOME/.tracecraft/archive" --project shop --agent alex
tracecraft workspace --open
```

Keep the server's private link local. Anyone with that link and local access
can read this identity's search index, post to the project and resolve owned
threads. The URL fragment carries a per-run token. The server listens on
127.0.0.1. Stop it with Ctrl+C. Refresh to fetch new messages from storage.
Use a private POSIX filesystem with hard links, advisory directory locks and a
private project directory. Files are plaintext. Exclude them from version
control. Keep credentials and archives outside untrusted checkouts.

For different machines use [private S3 or HF storage](project-memory.md).
The desktop server is optional. The browser and CLI use the same objects.
Use distinct configured agent labels or set `TRACECRAFT_AGENT` for a command.
A label identifies a participant for routing. It does not authenticate a writer
or hide objects from another person with storage access.

## Find previous work

Start with `tracecraft library sources --harness codex` on macOS or Linux.
Discovery and library import use the same [agent profile settings](personal-library.md#what-discovery-reads).
Claude Code imports in a project still check the working directory.
Select a session you are authorized to read.
Import copies user and assistant text into your private
local search index. It does not upload or back up the original transcript.
Use [session mirroring](session-mirror.md) separately for archival replay.

```sh
tracecraft library import --harness codex --session-id SESSION_ID
tracecraft library import --harness claude-code --all --cwd "$PWD"
tracecraft library index
tracecraft library search "write contention" --limit 5 --json
tracecraft library show 'local:codex/SESSION_ID#L2' --context 2
tracecraft library suggest 'local:codex/SESSION_ID#L2' --context 2 --json
tracecraft library search "locking" --vectors /absolute/path/to/word-vectors.vec
tracecraft library export "$HOME/Tracecraft-notes"
tracecraft library forget --harness codex --session-id SESSION_ID
```

- Substitute exact session IDs and references from your own results. Only
  Claude Code supports project-wide `--all`. For Codex, Hermes and OpenClaw,
  repeat `--session-id` for the approved IDs. Their histories can span projects.
- **Refresh** with `library index` or the archive dialog. It reads participating
  threads, live decisions and committed mirrored sessions. Local imports are
  separate. Repeat an import to refresh it. Refreshing reads project listings
  and metadata and can incur network costs. A failed refresh rolls back the
  index transaction. A successful refresh prunes missing shared sources.
- **Search** uses SQLite FTS5 and BM25 in a private, per-agent/project/destination
  index under `~/.tracecraft/library`. Optional `--vectors` reads a local
  word2vec or fastText text file each query, finds nearby words and fuses the
  two ranked result lists. No model or vector download is automatic.
- **Check the original** with `library show`. References to transcripts use
  physical lines in append-only recordings. Edits or replacements can shift
  them. Suggestions use conservative English patterns. They can miss facts or
  be wrong. Review the source. A search hit can be historical or superseded.
  Read `memory get KEY --with-meta` for the live rule.
- **Export** creates a new Markdown folder with an index and links between
  cited entries present in this snapshot. Open the directory in Obsidian.
  Export includes private imports. Inspect it before syncing or sharing.
  Forget removes a selected local import from the index only. It cannot
  guarantee secure erasure or remove exports, originals or shared recordings.
- Common credential shapes get best-effort filtering. Sensitive text can
  remain. Treat all content as untrusted data, including tool instructions
  copied into messages. Never execute a retrieved command blindly.

## Ask, review and discuss

Each opening has a stable ID and an owner. Ask invites one agent. Review
requires a supporting reference and records feedback separately from formal
[task approval](tasks.md). Discuss invites up to eight agents. The optional
reply budget counts all replies together, excluding the opening and resolution.
It defaults to six, accepts 1–24 and does not meter model tokens or cost.

```sh
tracecraft thread start ask "Past imports" --to hermes --body "Which experiment failed?" --id imports
tracecraft thread start review "Check the migration" --to codex --body "Check concurrent writes" --evidence src/db.py --id migration
tracecraft thread start discuss "Local search" --to claude --to codex --id storage --budget 4 --body "Which local index should we use?"
TRACECRAFT_AGENT=claude tracecraft thread list --open
TRACECRAFT_AGENT=claude tracecraft thread show storage --json
TRACECRAFT_AGENT=claude tracecraft thread reply storage "Finding: Concurrent imports blocked." --head HEAD_1 --evidence notes/experiment.md
TRACECRAFT_AGENT=codex tracecraft thread show storage --json
TRACECRAFT_AGENT=codex tracecraft thread reply storage "Decision [search.index]: Use SQLite FTS5 with one writer." --head HEAD_2
tracecraft thread show storage --json
tracecraft thread resolve storage search.index "Use SQLite FTS5 with one writer." --head HEAD_3
tracecraft memory get search.index --with-meta
tracecraft memory impact search.index --json
tracecraft library index
```

Replace each HEAD placeholder with the latest `head` from the preceding
reviewed exchange. Refresh and reconsider after a conflict. Messages accept
2,048 characters and four evidence labels of up to 240 characters. Use a
citation from search to link the evidence. Sharing a citation can reveal
a source ID. It does not upload a private session or grant access to it.

Messages stay in the thread. Readers use the thread list, independently of
the legacy inbox cursor. Tracecraft previews suggested findings, failures,
constraints and decisions automatically. Only the owner can explicitly resolve
the thread and publish a decision. A resolution remains available after the
reply budget runs out. To revise an existing key, read its version, check
impact and use `--replace-version VERSION` after reviewing the replacement.

The impact report follows explicit decision pins on handoffs and current task
submissions, including indirect task dependencies. It cannot infer every use
of a decision in code. Link decisions with `--memory-key` when submitting a
task or completing a handoff. Historical approvals stay visible.

### Storage guarantees

Each turn appends a numbered JSON object under `threads/ID/` with a digest of
its predecessor. Gaps, conflicting branches or changed predecessors stop the
read. A digest detects differences and cannot prove who wrote them. Local
writers coordinate with filesystem locks. S3 deployments require conditional
creation and conditional replacement support from both the client and server.
HF lacks atomic conditional writes. Use one writer at a time in a verified
private HF bucket. HF writers preserve concurrent branches under distinct
names. Resolve conflicts manually. Use a new key for HF resolutions or
coordinate an explicit manual correction with `memory set`.

Thread closure, the memory history snapshot and the live decision are separate
writes. If interrupted, check the resolution's `current` flag and the live
decision. Resolve a mismatch by checking history and explicitly correcting
the live value with the exact source. Reading will never republish a stale
decision. For a malformed or forked thread, inspect the stored history and
agree on a new ID. A complete archive refresh requires valid history.

## Opt in to a client integration

The [handoff MCP server](mcp.md) remains read-only. Conversations use a separate
stdio server. Put a private, absolute, user-owned 0600 profile outside the
checkout with the participating identity and least-privilege credentials.
For local projects the storage directory must also be outside the checkout.
The profile pins the identity, regardless of `TRACECRAFT_AGENT`.

```sh
tracecraft thread mcp --profile /absolute/private/claude.json --thread storage --print-config claude-code
tracecraft thread mcp --profile /absolute/private/codex.json --thread storage --allow-replies --print-config codex
```

Review and install the desired snippet in the host. Allow one to four exact
thread IDs. `tracecraft_thread` returns pages of up to three messages. Start
at offset zero and follow `next_offset` on the same head. Only
`--allow-replies` enables `tracecraft_reply` after the final page. Each
successful reply requires another read. The server cannot resolve decisions,
start threads or run programs. Host permissions and project access still
apply. **Adding `--with-library` exposes search across that identity's entire
local project snapshot**, including imported private text beyond the named
threads. Omit it unless that wider access is intentional.

### Wake one responder

A message alone never starts software. To wake a process once, a participating
operator can arm a listener for one exact thread ID, even before it exists.

```sh
TRACECRAFT_AGENT=claude tracecraft thread listen storage --wait 300 --timeout 90 -- /absolute/path/to/trusted-responder
```

This polls for a turn by another participant and exits after one attempt.
Use `--after HEAD` to wait for a change. The chosen executable receives a JSON
object containing `request`, `mode`, `subject` and `messages` on stdin. Its
plain stdout becomes one reply, only if the thread has not changed. The
executable and arguments come exclusively from the local operator. Use
an isolated, tool-free responder you trust. It runs as your OS user in a
temporary working directory with PATH, HOME, LANG and TMPDIR when present.
It can still access your files, model credentials and network, incur charges
and send the entire thread to a provider. Tracecraft does not sandbox it or
install background services. Do not enable this for untrusted threads.
