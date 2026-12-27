# Tracecraft for Hermes

This installer copies the [portable skill](../../plugins/tracecraft/skills/tracecraft/SKILL.md)
and adds a [Hermes terminal prerequisite](https://hermesagent.com/docs/user-guide/features/skills).
The legacy `SKILL.md` path here links to the portable skill. The installer works
even if your checkout doesn't support symlinks.

## Install and verify

Use the active profile's skills root. The example uses the default profile
unless you set `HERMES_HOME`. Run from a reviewed Tracecraft checkout in the
terminal environment the agent uses, with Tracecraft 0.5.0+ on PATH.

```sh
skills="${HERMES_HOME:-$HOME/.hermes}/skills"
tracecraft --version
python3 examples/install_skill.py hermes --skills-dir "$skills"
python3 examples/install_skill.py hermes --skills-dir "$skills" --install
hermes skills list
tracecraft demo
```

Without an action the installer previews the file. Verify one enabled local
`tracecraft` entry, then start a fresh private session and try
`/tracecraft show the offline demo`. The demo uses temporary data and needs no
credentials. Expect a corrected decision and one winner for the next step.

## Update or remove

Repeating the same install leaves the file unchanged. From a reviewed checkout,
choose one action with the same `skills` path.

```sh
python3 examples/install_skill.py hermes --skills-dir "$skills" --update
```

```sh
python3 examples/install_skill.py hermes --skills-dir "$skills" --uninstall
```

The installer checks the selected root for competing Tracecraft skills before
installing or updating. Hermes can hide an older category-level copy behind a
single listing. Check external skill directories separately. Updates and removal
preserve local edits and refuse unmanaged copies, including older installations
without a management comment. Move a reviewed backup outside discovery paths
before installing a fresh copy. Start a new session after changes.

The skill leaves Hermes' personal memory provider, recording settings and
credentials alone. Keep private results out of shared chats. See the
[plugin guide](../../docs/plugins.md) for project setup.
