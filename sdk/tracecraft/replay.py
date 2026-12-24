"""Plain-text rendering for recorded JSONL. Never execute or interpret tool content."""

from __future__ import annotations

import json


def printable(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    # Transcripts may contain terminal control sequences and bidi overrides.
    return "".join(c if c.isprintable() or c in "\n\t" else f"\\u{ord(c):04x}" for c in text)


def render_line(line: bytes, tools: bool = False) -> str:
    """Read Claude Code, Codex, OpenClaw and Hermes records as inert data."""
    try:
        entry = json.loads(line)
    except (ValueError, UnicodeError):
        return "[invalid JSON record]"
    if not isinstance(entry, dict):
        return "[unsupported record]"

    # Codex envelopes its events in payload, Claude Code and OpenClaw in message.
    event = entry.get("payload", entry.get("message", entry))
    if not isinstance(event, dict):
        event = entry
    role = event.get("role") or event.get("type") or entry.get("type") or "event"
    when = entry.get("timestamp") or event.get("timestamp") or "-"
    title = f"[{printable(when)}] {printable(role)}"
    if (
        role in ("function_call", "custom_tool_call", "tool_use")
        or str(role).endswith(("_call_output", "_tool_call_end", "_command_end"))
        or role in ("tool", "toolResult", "tool_result")
    ):
        name = printable(event.get("name") or event.get("tool_name") or "")
        return (
            f"{title} {name}\n{printable(event)}"
            if tools
            else f"{title} {name} [tool details hidden]"
        )

    content = event.get("content", event.get("text", event.get("message", "")))
    pieces = []
    for block in content if isinstance(content, list) else [content]:
        if isinstance(block, str):
            pieces.append(printable(block))
        elif isinstance(block, dict):
            kind = block.get("type")
            if kind in ("text", "input_text", "output_text") or kind is None and "text" in block:
                pieces.append(printable(block.get("text", "")))
            elif kind in ("tool_use", "tool_result", "toolCall", "toolResult"):
                label = printable(block.get("name") or kind)
                pieces.append(
                    f"[tool {label}] " + (printable(block) if tools else "[details hidden]")
                )
            else:
                pieces.append(f"[{printable(kind or 'attachment')}]")
    if event.get("tool_calls"):
        pieces.append(printable(event["tool_calls"]) if tools else "[tool details hidden]")
    return "\n".join([title, *pieces]).rstrip()
