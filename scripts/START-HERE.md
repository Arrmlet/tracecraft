# Tracecraft @VERSION@ CLI and plugins

Recover a handoff, verify a corrected decision and coordinate the next task.
The demo uses synthetic data and needs no account or storage credentials.

## Install the CLI

Open a terminal in the unpacked directory. These commands assume a POSIX
shell and Python 3.11 or later. Pip may download dependencies.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ./tracecraft_ai-@VERSION@-py3-none-any.whl
tracecraft --version
python -I scripts/verify_install.py
tracecraft resume --demo
tracecraft resume --demo --overview --json
tracecraft demo
```

The verifier exercises the installed CLI, both generated MCP configurations,
a real stdio tool call and a rejected out-of-scope request. Check for version
@VERSION@ and a correction from dollars to cents.
Run `tracecraft demo --interactive` to walk through each step.
S3 and MCP support are included. Only Hugging Face storage needs the optional
`python -m pip install './tracecraft_ai-@VERSION@-py3-none-any.whl[huggingface]'`.

## Search your own conversations

On macOS or Linux, run `tracecraft start` to check known history locations
for Claude Code, Codex, T3 Code, Hermes and OpenClaw. Expand a source and
pick a conversation. Import indexes the selected messages locally. Search
for a term you remember, then open a match to see its context. The
[personal library guide](docs/personal-library.md) covers private plaintext
storage, optional refresh, saved decisions and Markdown export.

## Try a developer and reviewer

With Git installed, run `python -I benchmarks/watch_smoke.py`. It creates
disposable worktrees, requests a correction and verifies the second submission.
The script never contacts a provider. For your own project see
[team setup and notifications](docs/tasks.md#start-a-local-team).
For earlier local wake-ups install
`python -m pip install './tracecraft_ai-@VERSION@-py3-none-any.whl[watch]'`.
The default install uses timed checks.

## Explore the shared workspace

Run `tracecraft workspace --demo --open` on macOS or Linux. Open **Resume**.
Compare the outdated checkout handoff with step `search` and task `client`.
Open **Team** and expand `client` to see the unmet dependency.
See [the recovery checks](docs/project-memory.md#check-before-resuming).
Follow a citation,
reply to the discussion and confirm a suggested decision. The demo project
is temporary. [The walkthrough](docs/workspace.md) covers private local setup,
searching previous sessions, Markdown export, agent conversations and the
optional conversation MCP server.

With Claude Code and Codex signed in, run
`tracecraft workspace --local-dir "$HOME/.tracecraft/conversations" --live --open`
and select **Ask Claude Code + Codex**. Each turn sends the selected thread to
the responding provider and uses your account allowance. See the
[live discussion guide](docs/workspace.md#talk-to-claude-code-and-codex).

## Try project memory offline

```sh
python -I benchmarks/capture_smoke.py
tracecraft mcp --demo --with-recall --print-config codex
```

[Automatic memory](docs/automatic-memory.md) covers capture, review, conflict
handling and retrieval. [Delegation](docs/tasks.md) adds independent review
and dependency checks. See [the 40-case benchmark](docs/memory-benchmark.md)
for measured recall and limitations. For exact counting, install
`python -m pip install './tracecraft_ai-@VERSION@-py3-none-any.whl[tokenizer]'`.
Capture hooks remain off until you explicitly configure them.

## Try a client in a temporary profile

On macOS or Linux with both client CLIs on PATH, the optional check below
installs each plugin in a disposable profile and compares all seven cached
skills to this release. Omit a host flag to skip that client. No model,
bucket or sign-in is needed.

```sh
python -I scripts/verify_install.py --host claude --host codex
```

## Add one integration per client

The following commands register a local marketplace and install seven skills.
Keep this trusted directory in place. Start a new client session with the
virtual environment active so the agent can find `tracecraft`.

### Claude Code

```sh
claude plugin marketplace add "$PWD"
claude plugin install tracecraft@tracecraft-plugins
claude plugin details tracecraft@tracecraft-plugins
```

Check for seven skills. Try `/tracecraft:setup Show only the offline demo`.

### Codex

```sh
codex plugin marketplace add "$PWD"
codex plugin add tracecraft@tracecraft-plugins
codex plugin list --marketplace tracecraft-plugins
```

Check for version @VERSION@ marked installed and enabled. Ask “Use Tracecraft
to show the offline demo.”

For [Hermes](examples/hermes-agent/README.md) and
[OpenClaw](examples/openclaw/README.md), use the standalone skill.
See the [plugin guide](docs/plugins.md) for setup, updates and removal.

## Verify the optional read-only MCP server

Plugin installation leaves MCP and recording off. Preview the configuration
for your client without changing settings.

```sh
tracecraft mcp --demo --print-config claude-code
tracecraft mcp --demo --print-config codex
```

Follow the [MCP guide](docs/mcp.md) to add the reviewed demo entry and
restart the client. Ask it to call `tracecraft_context` for step `api`, then
`tracecraft_read` for the handoff and linked decision. Expect a completed
step and a correction to cents. The server leaves unread mail untouched.

Before connecting real storage, review the [handoff walkthrough](docs/project-memory.md)
and [access restrictions](docs/mcp.md). Keep credentials outside this directory.
[Recording hooks](docs/hooks.md) require separate setup.
