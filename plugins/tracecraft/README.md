# Tracecraft

Use a handoff from another agent to verify a decision against your checkout,
identify the owner and choose a next step. This package provides skills only.
It installs no dependencies, starts no services and enables no automatic uploads.

Put `tracecraft` from `tracecraft-ai` 0.5.0 or later on the agent's PATH.
Start with “Use Tracecraft to show the offline demo.” No credentials are required.
For a real project, choose a private storage profile and authorize only the
specific actions you need. Keep returned content out of shared chats.

| Workflow | Request |
| --- | --- |
| setup | Check the CLI and prepare a private project |
| resume | Find decisions relevant to a file and verify the handoff against current code |
| remember | Search past conversations and check the impact of an approved decision |
| handoff | Pass a verified task outcome to the reviewer |
| team | Ask, review, discuss, delegate and check a specific submission |
| replay | Inspect a short section of a specific approved session |
| tracecraft | Use the portable workflow in Hermes, OpenClaw or another skills host |

Claude Code exposes commands such as `/tracecraft:resume`. On Codex, select the
Tracecraft plugin and describe the workflow. For other hosts, install just
[the portable skill](skills/tracecraft/SKILL.md). Use a single installation per host.

For local development, add the parent repository root as a marketplace and
install `tracecraft@tracecraft-plugins`. After the marketplace has shipped to the
default branch, current Claude Code versions also accept the shortcut below.

```text
/plugin install tracecraft --marketplace Arrmlet/tracecraft
```

From the marketplace root, see `docs/plugins.md` for installation and privacy
details. Run `python -I scripts/verify_install.py` there to check the CLI
and the read-only MCP demo. MCP and recording each require separate setup.
Optional `tracecraft_recall` ranks only approved live decisions linked to a
directed step. Respect the configured scope. Never bypass a denied lookup.

Start with a local capture preview before sharing any candidates. Publishing
candidates leaves live decisions unchanged. Only use `tracecraft memory set`
after explicit approval for the key, value and destination. Claude Code and
Codex hooks require separate opt-in. The `--memory-only` mode can share
candidates from earlier turns. The default recording mode uploads transcripts.

[Source code](https://github.com/Arrmlet/tracecraft)
