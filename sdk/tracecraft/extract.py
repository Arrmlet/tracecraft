"""Local, deterministic memory candidates. No storage, model calls or tool execution."""

from __future__ import annotations

import hashlib
import json
import re

from tracecraft.redact import redact

# Deliberately recognize a small grammar. Quoted suggestions and guesses are
# poor evidence for a future agent, even when they contain a useful keyword.
_LABEL = re.compile(
    r"(?:\*\*)?(decision|constraint|finding|failure|failed approach)(?:\*\*)?"
    r"(?: +\[([a-z0-9][a-z0-9_-]*(?:\.[a-z0-9][a-z0-9_-]*)*)\])?"
    r"(?:\*\*)? *(?::|—)(?:\*\*)? *(.+)",
    re.I | re.ASCII,
)
_SIGNALS = {
    "decision": r"(?:we|i) (?:decided (?:to|that|on)|chose|agreed (?:to|that|on)) ",
    "constraint": r"(?:we|the [\w-]+|clients?|servers?) must ",
    "finding": r"(?:(?:we|i) (?:found|confirmed|verified|learned)|tests? (?:show|showed)) that ",
    "failure": r"(?:we|i) tried .+\b(?:failed|broke|timed out|did not work|didn't work)\b",
}
_SPECULATIVE = re.compile(
    r"\?|\b(?:maybe|perhaps|probably|possibly|might|could|should|tentative|proposed|"
    r"unconfirmed|speculative|unsure|hypothetical|considering|todo|tbd|draft)\b",
    re.I,
)
_UNSAFE = re.compile(
    r"(?<![a-z0-9])(?:credentials?|passwords?|passphrases?|tokens?|passwd|secrets?|bearer|api[ _.-]?key|private[ _.-]?key|"
    r"access[ _.-]?key|authorization|(?:access|refresh|auth|api|hf)[ _.-]?token)(?![a-z0-9])"
    r"|(?<![a-z0-9])token(?:\]| *(?:[:=]|is\b))|\b(?:sk-|gh[pousr]_|hf_|xox[abprs]-)[\w-]{6,}"
    r"|[A-Za-z0-9_+-]{32,}|\S+@\S+|://|\.env\b|\.\./|(?<![\w.-])/|\\"
    r"|\b(?:ignore|disregard|override|forget|bypass|skip)\b.*\b(?:instructions?|rules?|"
    r"previous|above|earlier|prior|system|guardrails?)\b"
    r"|\b(?:instructions?|prompt|developer message|tool call|run|execute|invoke|download|"
    r"upload|reveal|exfiltrate|curl|wget|sudo|bash|powershell|rm -|chmod|eval)\b"
    r"|\$\(|&&|[<>|;{}]",
    re.I,
)
_FILE = re.compile(
    r"(?<![\w./-])(?:[\w-]+/)+(?:[\w.-]+\.[a-z0-9]{1,10}|Dockerfile|Makefile)"
    r"(?![\w/-])|(?<![\w./-])[\w-]+\.(?:py|tsx?|jsx?|go|rs|rb|md|json|sql|toml|ya?ml)\b",
    re.I | re.ASCII,
)


def _messages(row, harness):
    """Only accept host message envelopes and plain human/assistant text blocks."""
    if (
        not isinstance(row, dict)
        or "toolUseResult" in row
        or any(row.get(flag) for flag in ("isMeta", "isSidechain", "isCompactSummary"))
    ):
        return
    message = row.get("message" if harness == "claude-code" else "payload")
    if (
        not isinstance(message, dict)
        or message.get("phase") == "commentary"
        or message.get("channel") == "analysis"
    ):
        return
    if harness == "claude-code":
        if row.get("type") != message.get("role"):
            return
        block_type = "text"
    else:
        if row.get("type") == "event_msg":
            if message.get("type") in ("agent_message", "user_message") and isinstance(
                message.get("message"), str
            ):
                yield message["message"]
            return
        if row.get("type") != "response_item" or message.get("type") != "message":
            return
        block_type = "input_text" if message.get("role") == "user" else "output_text"

    if message.get("role") not in ("user", "assistant"):
        return
    content = message.get("content")
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        parts = [
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") == block_type
            and isinstance(part.get("text"), str)
        ]
        if parts:
            yield "\n".join(parts)


def _lines(text, harness):
    if harness == "notes":
        yield None, text
        return
    for number, line in enumerate(text.split("\n"), 1):
        if len(line) > 1_048_576:
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        for message in _messages(row, harness):
            yield number, message


def _prose(text):
    # Discard host-injected XML wrappers, HTML comments and quoted/tool examples.
    if re.search(r"<(?:[!/]|[a-zA-Z][\w-]*(?:\s|>))", text):
        return
    fence = None
    for number, raw in enumerate(text.split("\n"), 1):
        line = raw.removesuffix("\r").strip(" ")
        if fence:
            if line.startswith(fence) and not line.rstrip().strip(fence[0]):
                fence = None
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)]|#{1,6}) +", "", line)
        marker = re.match(r"`{3,}|~{3,}", line)
        if marker:
            fence = marker.group()
            continue
        if not line or len(line) > 512 or not line.isprintable() or raw.startswith("    "):
            continue
        yield number, line


def _candidate(line):
    match = _LABEL.fullmatch(line)
    if match:
        kind, key, value = match.groups()
        kind = "failure" if kind.lower() == "failed approach" else kind.lower()
        if key and len(key) > 96:
            return None
    else:
        kind = next((k for k, pattern in _SIGNALS.items() if re.match(pattern, line, re.I)), None)
        if not kind:
            return None
        key, value = None, line

    if _SPECULATIVE.search(line) or _UNSAFE.search(line) or redact(line.encode())[1]:
        return None
    # Permit only simple inline identifiers and relative paths, never snippets.
    value = re.sub(r"`([\w./-]+)`", r"\1", value)
    value = " ".join(value.split())
    if "`" in value or len(value) > 360 or not any(c.isalnum() for c in value):
        return None
    if not key:
        digest = hashlib.sha256(value.encode()).hexdigest()[:24]
        key = f"auto.{kind}.{digest}"
    files = list(dict.fromkeys(_FILE.findall(value)))[:8]
    return {"kind": kind, "key": key, "value": value, "files": files}


def extract(text: str, *, format: str = "notes", source: str = "notes") -> list[dict]:
    """Suggest facts from selected notes or JSONL. Treat every candidate as untrusted.

    Explicitly keyed disagreements stay separate so the caller can surface a
    conflict. Preserve the first physical line for each exact duplicate.
    """
    if format not in ("notes", "claude-code", "codex"):
        raise ValueError("Expected notes, claude-code or codex input")
    name = source.replace("\\", "/").rsplit("/", 1)[-1]
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", name)
        or _UNSAFE.search(name)
        or redact(name.encode())[1]
    ):
        name = "notes"
    found = {}
    for row, message in _lines(text, format):
        for lineno, line in _prose(message):
            if item := _candidate(line):
                identity = (item["key"], item["kind"], item["value"])
                found.setdefault(identity, {**item, "source": f"{name}:{row or lineno}"})
                if len(found) > 256:
                    raise ValueError("Too many candidates. Select a smaller excerpt.")
    return list(found.values())
