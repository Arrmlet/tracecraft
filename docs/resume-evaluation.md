# Evaluating `tracecraft resume`

This check answers one question. Can the recipient distinguish a usable handoff from work that needs verification, a prerequisite or another owner? The six cases run against an installed CLI in fresh, synthetic local projects. The script needs Python 3.11+, Git on the system path and a POSIX filesystem. It uses only the Python standard library in the driver.

## Try a clean installation

Start in the checkout containing [the harness](../benchmarks/resume_acceptance.py). Set `target` to a **separate clean checkout** of the revision under test. The two branches can be tested together without merging. Check the printed commit and make sure the status output is empty. Use a trusted build. The installation step may fetch dependencies.

```sh
target=/absolute/path/to/product-checkout
git -C "$target" rev-parse HEAD
git -C "$target" status --porcelain
proof=$(mktemp -d)
python3 -m venv "$proof/venv"
py="$proof/venv/bin/python"
"$py" -I -m pip install "$target/sdk"
"$py" -BI -m tracecraft.cli --version
python3 -BI benchmarks/resume_acceptance.py --python "$py"
```

With a prebuilt wheel and a directory containing its dependencies, the install line can instead be `"$py" -I -m pip install --no-index --find-links "$wheels" "$wheel"`. Record which Git revision produced the wheel. The package version alone cannot distinguish development commits.

The last command prints a JSON scorecard. Exit 0 requires `passed` and `total` to both equal 6. Exit 1 identifies failed cases by name and diagnostic. Exit 2 indicates a setup or invocation problem. A successful run needs no login or remote storage. The harness removes the fixture directories on exit. The virtual environment stays in `$proof` for inspection.

## What each case tests

| Case | Input or isolated change | Expected state |
| --- | --- | --- |
| `handoff` | Complete `api` addressed to the active recipient with unchanged memory and a clean pinned revision | `ready` |
| `changed_memory` | Replace the linked decision with a long multilingual correction | `verify` |
| `changed_git` | Move the clean checkout to a different commit | `verify` |
| `missing_part` | Request `--session codex example` with the last committed part missing | `verify` |
| `dependency` | Inspect `--task client` assigned to the recipient while its dependency awaits approval | `blocked` |
| `claimed_successor` | Request `--next-step client` after another agent claimed it | `owned` |

The first case also requires three separate ready controls to pass. They cover a handoff without decision links, an explicitly named but unclaimed successor and the intact two-part recording. Nine CLI probes produce six scores.

Every probe requests JSON with a 768-byte budget. The harness checks the expected state, the recipient on ready handoffs, reason codes on unsafe outcomes, and the actual UTF-8 size of the brief against both `used` and `budget`. A distinct marker detects a stale proposed action in an unsafe brief. Unrelated mail, memory and transcript markers must stay out of the output. The checks allow different diagnostic codes and human wording.

## Evidence and limits

At the pre-feature baseline `0fd0fb7`, all six cases failed with `resume_unavailable` and the driver exited 1. This negative control detects an installation missing the command. Run the harness explicitly against the candidate build before integration.

Each probe gets a copy of the same clean Git fixture, a fresh home, a private local profile and a restricted environment. Only fixture commits disable signing. Setup uses public CLI commands and a synthetic session manifest. The driver compares file contents and metadata before and after each probe, including claims, inbox cursors, the profile and the checkout. A Python audit hook blocks ordinary network connections, JSONL opens and non-Git command launches. These checks cannot contain an untrusted executable or observe every native operation.

This evaluation covers the local CLI. Remote storage behavior, concurrent writers, the browser, MCP, model quality and the time a human needs to resume require separate checks.
