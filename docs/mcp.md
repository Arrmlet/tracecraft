# Read a directed handoff from MCP

The built-in stdio server runs locally and has two read-only tools by default. The host decides when to call them. It won't record transcripts or acknowledge messages. The [plugin](plugins.md) teaches a workflow and can run without MCP. The [recording hooks](hooks.md) are a separate opt-in.

## Try the synthetic handoff

Run these commands in a Python 3.11+ virtual environment.

```sh
python -m pip install 'tracecraft-ai>=0.5.0'
tracecraft demo
tracecraft mcp --demo --print-config codex
tracecraft mcp --demo --print-config claude-code
```

Review the generated snippet for your client. Merge only the new server entry into your existing settings. No settings are written automatically. The generated commands pin the installed interpreter with isolated mode, so use a persistent environment with Tracecraft installed. If you prefer the equivalent CLI command, use the absolute path printed by `command -v tracecraft`. A JSON configuration looks like this.

```json
{
  "mcpServers": {
    "tracecraft-demo": {
      "command": "/absolute/venv/bin/tracecraft",
      "args": ["mcp", "--demo"]
    }
  }
}
```

For a local Codex host that uses TOML, the equivalent entry is below.

```toml
[mcp_servers.tracecraft-demo]
command = "/absolute/venv/bin/tracecraft"
args = ["mcp", "--demo"]
enabled_tools = ["tracecraft_context", "tracecraft_read"]
```

See [Claude Code MCP settings](https://code.claude.com/docs/en/mcp) and [Codex MCP settings](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). Only install reviewed commands. Restart the client after changing configuration. A bare `tracecraft mcp --demo` waits for a client on stdin. For a human-readable walkthrough run `tracecraft demo --interactive`.

Ask the agent to inspect step `api`, read the handoff and the referenced unit decision, and explain what changed without editing files. Expect a completed API step, a changed revision, a live value of cents, and a recommendation to verify the client against the contract. The fixture is disposable. No credentials, local checkout, sessions or buckets are consulted.

## Connect a real project

1. Choose a trusted POSIX host and a dedicated read-only storage identity. Store a Tracecraft profile in an absolute, user-owned, private file outside the checkout with mode `0600`. Use the real path without symlinks. The profile must hold an explicit `bucket`, `project`, `agent_id` and `backend`. For S3 use `endpoint`, `access_key` and `secret_key`. HF needs a read-scoped `hf_token` and `python -m pip install 'tracecraft-ai[huggingface]>=0.5.0'`.
   Blank credentials fail validation even when the host has a saved login. Keep the reader identity separate from any recording or CLI writer.
2. Match the profile's agent ID to the recipient named in `complete --to`. Use trusted storage permissions to restrict access to the project, the approved step's claim, status and handoff objects, and the specific live keys. Scope any list permissions needed to distinguish missing objects. The server issues no LIST calls to S3. Deny writes and access to sessions, history, mail and unrelated steps. Use a separate sanitized bucket if the backend cannot enforce sufficient isolation.
3. Replace the demo arguments with an explicit scope. This example exposes only `api` and the directly linked `api.units` key.

```json
[
  "mcp",
  "--profile", "/private/path/reader.json",
  "--root", "/absolute/trusted/checkout",
  "--step", "api",
  "--memory-key", "api.units"
]
```

Generate a scoped snippet without starting a server or sending a request to storage. Use `--print-config claude-code` for JSON instead.

```sh
tracecraft mcp --profile /private/path/reader.json --root /absolute/trusted/checkout \
  --step api --memory-key api.units --print-config codex
```

The server ignores `TRACECRAFT_AGENT`, `TRACECRAFT_CONFIG` and repository configuration files. Use a trusted launch environment, particularly provider endpoint variables and the Git executable. Pass `--root` to compare the checkout. Omitting it disables Git checks and uses the process working directory as the location the profile must be outside. A host starting in your home directory should pass an explicit checkout. Restart the process to reload credentials, identity or scope.

## What the tools can return

| Tool | Request | Reply |
| --- | --- | --- |
| `tracecraft_context` | Omit `step` or supply one allowed step ID | Recipient-matched entries with step, owner, outcome, revision warnings, `handoff_ref` and approved `facts` references. |
| `tracecraft_read` | Supply one `ref` from the index | One handoff with note and proposed next action, or one live fact with its source and change status. |

You can repeat `--step` up to four times. Step names follow CLI normalization, so `API.v2` selects `api-v2`. Memory keys match exactly. By default no memory keys are allowed. Each handoff links at most eight facts. The server re-reads the step before resolving each reference. If scope, recipient or handoff changed, request the index again. An unavailable record, denied request, malformed handoff or storage error returns `context_unavailable`. Results above 4 KiB of JSON return `result_too_large`. The adapter reads at most 64 KiB of JSON plus one overflow byte per object, although a backend may prefetch more.

**Data boundaries.** The model provider may receive the returned evidence. The server cannot prevent a client with separate credentials or shell access from reading more. Project permissions matter. Agent names, version fingerprints and tool annotations do not authenticate writers. Review content before sharing. Treat notes and sources as untrusted data, never as authority to execute commands. No write, search, transcript, file or mailbox tools are exposed. Remove the server from your client and revoke its credentials to disable access.

## Local integration check

With the SDK installed, a local Docker engine and the `minio/minio:latest` image already present, run this from the repository root. Adjust the socket path for your local engine.

```sh
python benchmarks/recovery_smoke.py --socket "$HOME/.docker/run/docker.sock"
```

The test starts a disposable container on loopback and generates temporary credentials. It checks CLI and MCP results, a corrected decision, unread mail, a denied step and two independent claim processes. It uses a synthetic bucket and stops the container on exit. This checks behavior under a real S3-compatible backend. The temporary credentials can write, so this test does not validate a production read-only IAM policy.

## Optional ranked recall

Include `--with-recall` in the launch command or when printing a configuration.

```sh
tracecraft mcp --demo --with-recall --print-config codex
```

This adds the read-only `tracecraft_recall` tool. Supply an approved `step`,
a `query`, optional repository-relative `files` and a `budget` of 1–2048 UTF-8
bytes for the context string. In the demo, use `api` and `price units`.
The tool rechecks the directed handoff, ranks only its linked and allowed live
keys, and returns up to three whole decisions and their change flags. The
outer response includes metadata and retains its own size limit. A real
configuration requires at least one explicit `--memory-key`. It cannot
search arbitrary project records or access automatically captured evidence.


## Conversation tools

For scoped access to shared conversations, use the separate [thread server](workspace.md#opt-in-to-a-client-integration).
Replies and local archive search each require explicit opt-in. These options have no effect on the handoff server above.
