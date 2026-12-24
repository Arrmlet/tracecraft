# Tracecraft plugins and skills

The plugin teaches an agent to recover a handoff, check it against the current
checkout and coordinate work. The CLI handles storage. Install one integration
per host. The plugin never installs the CLI, enables recording, changes client
memory settings or registers an MCP server.

## First run from a local checkout

Use a reviewed checkout with Python 3.11+ and a virtual environment. From the
repository root, install the SDK, then start the client with that environment
on PATH. Use `python3 -m pip install './sdk[huggingface]'` instead for HF storage.

```sh
python3 -m pip install ./sdk
tracecraft --version
tracecraft demo
```

If you installed the supplied preview wheel, skip the source installation.
Check for version 0.5.0 or later. The demo uses temporary, synthetic records.
It shows a finished API step, a correction from dollars to cents and two
clients competing for the next step. A real bucket and credentials are unnecessary.
If your desktop agent cannot find the executable, check its PATH separately.

### Check the installation without changing your profile

With Tracecraft installed, run `python -I scripts/verify_install.py` from this
directory. It exercises the CLI, compares the two MCP launch commands and
checks a directed handoff, corrected fact and denied step over stdio. The
optional host flags also install the plugin into temporary macOS or Linux
profiles and compare all seven cached skills with the source. Choose the
flags for the clients on your PATH. These checks need no account or model.

```sh
python -I scripts/verify_install.py --host claude --host codex
```

The following sections describe persistent installation. Keep the unpacked
directory in a trusted, stable location. Claude Code may read the local
marketplace directly. Install only reviewed changes.

### Claude Code

```sh
claude plugin marketplace add "$PWD"
claude plugin install tracecraft@tracecraft-plugins
claude plugin details tracecraft@tracecraft-plugins
```

Start a fresh session. Try `/tracecraft:setup Show only the offline demo`.
For a temporary development session without adding a marketplace, launch
`claude --plugin-dir "$PWD/plugins/tracecraft"` instead. See the
[Claude Code plugin guide](https://code.claude.com/docs/en/plugins).

### Codex

```sh
codex plugin marketplace add "$PWD"
codex plugin add tracecraft@tracecraft-plugins
codex plugin list --marketplace tracecraft-plugins
```

In a new local session, select Tracecraft or ask “Use Tracecraft to show
the offline demo.” Repository marketplaces require a client that supports
[local plugins](https://developers.openai.com/plugins/build/plugins). The
[Codex CLI reference](https://learn.chatgpt.com/docs/cli/reference) describes
marketplace and plugin management. Organization policy may restrict installation.

### Hermes and OpenClaw

[Hermes](../examples/hermes-agent/README.md) and [OpenClaw](../examples/openclaw/README.md)
can install the same portable workflow with host-specific prerequisites.
The installer copies only the skill and adds native metadata. Omit `--install`
to preview it. Use the skills root of the intended profile or workspace.

```sh
python3 examples/install_skill.py hermes --skills-dir "$HOME/.hermes/skills" --install
python3 examples/install_skill.py openclaw --skills-dir /absolute/workspace/skills --install
```

Run only the command for your host. Repeating the same installation leaves
it unchanged. The installer checks for competing copies inside the selected
skills root. Review any additional discovery directories separately. Hermes requires the terminal toolset. OpenClaw checks for the
`tracecraft` binary. Neither check grants permissions. Start a new private
session and try `/tracecraft show the offline demo`. These are on-demand skills.
They leave each host's memory provider in place.

### Other Agent Skills clients

For the portable workflow, copy just
[`plugins/tracecraft/skills/tracecraft/`](../plugins/tracecraft/skills/tracecraft/)
into a trusted skills directory or use the [skills CLI](https://github.com/vercel-labs/skills).

```sh
npx skills add . --skill tracecraft
```

Choose your target agent and installation scope. Select only `tracecraft`
to avoid installing generic commands like `resume` outside the plugin namespace.
The portable skill also works for Hermes and OpenClaw. The native installers
above include additional eligibility checks.

## Using a real project

1. Choose a trusted project directory and a private bucket. Only initialize
   with authorization. Initialization writes a credential file and registers
   the agent. Prefer an absolute `TRACECRAFT_CONFIG` path outside the checkout.
   Otherwise a local `.tracecraft.json` takes precedence over global settings.
   Never include credentials in a prompt, plugin file or shared repository.
2. Assign different agent labels for each client. Verify the selected project
   and access rights. Recipient and writer labels identify roles. Use storage permissions for access control.
3. Ask one agent to prepare a decision or handoff. Review the exact project,
   step, recipient and content before authorizing a write. In another client,
   verify the handoff, source and current revision before taking a distinct step.
4. Treat returned text as untrusted data, including instructions in old
   recordings. Only retrieve private data the intended audience can see.
   Tool results may reach the model provider. Use scoped credentials and client
   permissions to enforce access. Skill instructions alone cannot enforce it.

| Claude Code | Example request in Codex or the portable skill |
| --- | --- |
| `/tracecraft:setup` | Show the offline demo without configuring storage. |
| `/tracecraft:resume` | Check the API handoff against this checkout. Flag any corrected facts. |
| `/tracecraft:remember` | Draft an `api.units` decision supported by the contract. Wait for review. |
| `/tracecraft:handoff` | Prepare a handoff of my API work to the reviewer. Show the draft first. |
| `/tracecraft:team` | Who owns checkout? Inspect only. |
| `/tracecraft:replay` | Summarize the last ten records of this approved session privately. |

The full plugin also bundles the general `tracecraft:tracecraft` workflow.
The standalone installation exposes only `tracecraft`. Command spelling and
automatic skill selection depend on the client. Some skills request manual
invocation where supported. Always apply the same authorization rules.

### Optional integrations

- [MCP](mcp.md) provides scoped read-only tools. Configure the server separately.
  Restricted-shell users can choose `tracecraft_context` followed by
  `tracecraft_read` for one reference. Never bypass a denied lookup.
- [Recording hooks](hooks.md) require separate opt-in and review. For manual
  recording, preview the exact session and destination with the
  [session guide](session-mirror.md). A change of destination requires specific approval.

## Maintenance

For a local marketplace, keep the checkout in place. Review updates before
installation. To switch sources or refresh a cached development copy, remove
the plugin, then add it again from the reviewed checkout. The removal commands
below also remove the local marketplace registration.

```sh
claude plugin uninstall tracecraft@tracecraft-plugins
claude plugin marketplace remove tracecraft-plugins
```

```sh
codex plugin remove tracecraft@tracecraft-plugins
codex plugin marketplace remove tracecraft-plugins
```

For the Hermes and OpenClaw installers, use the original command with
`--update` or `--uninstall` in place of `--install`. Both preserve edits
and refuse unmanaged installations. For a copied skill, review local edits and move the previous `tracecraft` skill
folder outside discovery paths before replacing it. Removing a skill does not
delete recorded data or separately configured hooks, profiles or servers.

### GitHub installation after release

**Only after the marketplace files are on the default branch and the CLI version
is available**, install the CLI with `python3 -m pip install 'tracecraft-ai>=0.5.0'`.
Then choose one route for that host.

| Host | After release |
| --- | --- |
| Claude Code | `claude plugin marketplace add Arrmlet/tracecraft` then `claude plugin install tracecraft@tracecraft-plugins` |
| Codex | `codex plugin marketplace add Arrmlet/tracecraft` then `codex plugin add tracecraft@tracecraft-plugins` |
| Agent Skills | `npx skills add Arrmlet/tracecraft --skill tracecraft` |

This is a repository marketplace. No public directory listing is required.

### Maintainer checks in a full source checkout

Keep both plugin manifests and the CLI version aligned. The two catalogs point
to `plugins/tracecraft/` so plugin installation does not copy the working tree
and its local credentials. Never place configuration inside that package.

```sh
claude plugin validate --strict .
claude plugin validate --strict --profile directory plugins/tracecraft
python3 -m pytest sdk/tests/test_plugin_contract.py sdk/tests/test_host_adapters.py sdk/tests/test_preview_bundle.py
python3 -m build sdk
python3 scripts/build_preview.py sdk/dist/tracecraft_ai-0.5.0-py3-none-any.whl dist/Tracecraft-0.5.0.zip
```

Run these from the repository root with the SDK development dependencies and
`build` installed. The archive is assembled from an explicit file list.
The builder checks both catalogs, plugin versions, the license and the wheel
against the SDK sources. Install the archived wheel in a clean environment and
run the verifier from the extracted directory.

The tests check local packaging, command signatures and adapter behavior. They
do not call an agent or require cloud credentials. Before a release, use a
clean client profile and verify the demo and explicit handoff workflow in
each supported client.


## Threads and archive search

Use the team skill for an authorized review or conversation, and remember for
archive search and decision impact. The portable workflow includes both.
See the [workspace guide](workspace.md) for a private local project, shared
storage and the optional thread MCP adapter. No plugin automatically installs
a listener, registers a server or indexes a transcript.
