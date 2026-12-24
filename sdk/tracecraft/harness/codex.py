"""Codex CLI adapter.

Codex writes session rollouts under
  ~/.codex/sessions/<YYYY>/<MM>/<DD>/rollout-<YYYY-MM-DDThh-mm-ss>-<id>.jsonl

Codex stores sessions by date. Discovery walks every date directory, so
the CLI requires an exact ID before selecting a rollout for recording.
"""

from __future__ import annotations

import re
from pathlib import Path

from .base import FileTailHarness, Session


_ROLLOUT_RE = re.compile(
    r"rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-(?P<id>[A-Za-z0-9_-]+)\.jsonl$"
)


class CodexHarness(FileTailHarness):
    name = "codex"

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (Path.home() / ".codex" / "sessions")

    def _all_rollouts(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        # YYYY/MM/DD/rollout-*.jsonl
        return list(self.root.glob("*/*/*/rollout-*.jsonl"))

    def discover(self, cwd: Path) -> list[Session]:
        # Codex sessions are not partitioned by cwd; return everything we see.
        # The mirror loop / caller decides which session to actually follow.
        del cwd
        sessions: list[Session] = []
        for path in self._all_rollouts():
            m = _ROLLOUT_RE.search(path.name)
            session_id = m.group("id") if m else path.stem
            sessions.append(Session(path=path, session_id=session_id))
        return sessions
