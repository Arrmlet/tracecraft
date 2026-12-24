# Optional turn recording for Claude Code and Codex

**For automatic memory without full transcripts**, see [memory-only checkpoints](automatic-memory.md#automatic-checkpoints-without-transcript-mirroring).
The commands below describe the full recording mode.

The [plugins](plugins.md) work without recording. On a local POSIX host, you can opt in to a background checkpoint after each completed turn. Only enable this in projects where you have permission to archive full conversations.

**The first checkpoint can include the entire existing transcript.** This includes prompts, outputs, code, tools and any other material the host put in that file. Tracecraft also stores source paths, the project directory and the profile's agent name in metadata. The default redactor masks some recognizable token formats. It cannot remove all secrets or private data.

## Prepare a private destination

Use an installed copy of Tracecraft 0.5.0 in a trusted, persistent virtual environment outside the repository. The generated command pins its Python interpreter and runs in isolated mode. Run that interpreter's `python -I -m tracecraft.cli --version` to check the installation. Avoid ephemeral tool environments, source-only `PYTHONPATH` installs and user-site installs for this workflow.

Select a trusted Tracecraft JSON profile stored outside the repository. It must be owned by you, readable only by you (mode `0600`), and free of symlinks. If creating a new profile, set `TRACECRAFT_CONFIG` to its absolute path when running [the usual setup](../README.md). Initialization writes credentials and registers your agent. Use only a private destination with limited credentials. For this hook, allow listing the scoped session prefix, reading metadata and writing session parts and metadata. Confirm your own S3 access policy. The HF adapter also checks bucket visibility before recording and skips public or unverifiable buckets.

Pinned profiles require an explicit `backend`, `bucket`, `project` and `agent_id`.
Include `endpoint`, `access_key` and `secret_key` for S3, or `hf_token` for HF.
The hook refuses incomplete profiles even if the machine has a saved login.
Keep the writer profile separate from the [read-only MCP profile](mcp.md).

## Generate and review the commands

From the exact project directory, use the command for your host. Neither command installs hooks, changes your profile or contacts storage.

```sh
tracecraft hooks config --harness claude-code --root "$PWD" \
  --profile "$HOME/.tracecraft/shop.json" --remind

tracecraft hooks config --harness codex --root "$PWD" \
  --profile "$HOME/.tracecraft/shop.json" --remind
```

Review the printed JSON. The `Stop` handler enables background recording with a 30-second timeout. The optional `SessionStart` handler emits a fixed local reminder to verify the handoff. It never loads a profile or fetches bucket text. Omit `--remind` to skip it, or install only the `SessionStart` entry for a reminder without uploads.

Merge the selected entries into the existing `hooks` object in your user settings. Preserve other handlers. Keep these machine-specific commands out of version control.

| Host | Private user file | Apply |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/hooks) | `~/.claude/settings.json` | Start a new local session and inspect `/hooks`. |
| [Codex](https://learn.chatgpt.com/docs/hooks) | `~/.codex/hooks.json` | Use `/hooks` to review and trust the specific definition, then start a new local session. |

The recording command pins the backend, endpoint, bucket, project and agent name by fingerprint. Regenerate and review it after changing the destination, interpreter or checkout. Local `.tracecraft.json`, `TRACECRAFT_CONFIG` and `TRACECRAFT_AGENT` overrides cannot select a different recording profile. Use a trusted shell environment and trusted host settings. Hooks are local programs running with your user's privileges.

## Verify and disable

Try a fresh non-sensitive session and complete a test turn. After the background checkpoint finishes, verify the full session ID and last upload in the destination.

```sh
TRACECRAFT_CONFIG="$HOME/.tracecraft/shop.json" tracecraft session list
```

Remove the Tracecraft entries from the user file and start a new session to disable recording. This leaves existing remote objects intact. There is no detached watcher to stop.

## When a checkpoint is skipped

- The host must report the exact configured working directory, session ID and absolute transcript path on a main-session `Stop` event. Tracecraft never guesses a session by modification time.
- Supported paths use the default `~/.claude/projects/<encoded-directory>/<session-id>.jsonl` or `~/.codex/sessions/YYYY/MM/DD/rollout-<timestamp>-<session-id>.jsonl` layout. The transcript must be a regular user-owned file with matching native session metadata. Custom storage paths, unsupported schemas, symlinks and mixed project metadata are skipped.
- Oversized hook events (over 4 MiB), pending deltas over 32 MiB, malformed data, destination conflicts or storage failures skip the checkpoint. The record callback suppresses output and provider errors. Later turns can retry pending bytes. Use [manual mirroring](session-mirror.md) to diagnose skipped checkpoints and review large sessions.
- Only complete lines present on disk at checkpoint time can be uploaded. [Claude's Stop event](https://code.claude.com/docs/en/hooks#stop) can precede the final transcript write, and [Codex transcript paths](https://learn.chatgpt.com/docs/hooks#common-input-fields) can be absent or change format. Interruptions and closing a host can also prevent a checkpoint. If the final turn matters, verify the stored session and run an explicit one-shot mirror after the transcript has flushed.
