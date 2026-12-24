# Tracecraft for OpenClaw

Install one [OpenClaw skill](https://docs.openclaw.ai/tools/skills) with a
`metadata.openclaw.requires.bins` check for the Tracecraft executable.

## Install and verify

Run from a reviewed Tracecraft checkout. Replace the path with the active
agent's absolute workspace skills directory. To share the skill across all
local agents, choose `$HOME/.openclaw/skills` instead. Make Tracecraft 0.5.0+
available on both the host and the agent sandbox PATH.

```sh
skills="/absolute/workspace/skills"
tracecraft --version
python3 examples/install_skill.py openclaw --skills-dir "$skills"
python3 examples/install_skill.py openclaw --skills-dir "$skills" --install
openclaw skills info tracecraft --json
tracecraft demo
```

Without an action the installer previews the file. Check that `filePath` points
to your installation and that `eligible` and `commandVisible` are true. Select
the intended workspace with `--agent` if needed. Try
`/tracecraft show the offline demo` in a new private session. The demo needs no
credentials and should show a corrected decision and one winning claim.

## Update or remove

Repeating the same install leaves the file unchanged. From a reviewed checkout,
choose one action with the same `skills` path.

```sh
python3 examples/install_skill.py openclaw --skills-dir "$skills" --update
```

```sh
python3 examples/install_skill.py openclaw --skills-dir "$skills" --uninstall
```

The installer checks the selected root for competing Tracecraft skills before
installing or updating. Check workspace and shared search paths separately.
Updates and removal refuse local edits and unmanaged copies, including older
installations without a management comment. Move a reviewed backup outside
discovery paths before installing a fresh copy. Start a new session after changes.

This adapter does not import memories, sync messages, grant permissions or
enable recording. Keep credentials outside the skill directory. See the
[plugin guide](../../docs/plugins.md) for project setup.
