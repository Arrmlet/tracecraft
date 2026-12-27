"""Shared validation of small, untrusted collaboration records."""

import re

import click

from tracecraft.redact import redact


def require(condition, message):
    if not condition:
        raise click.ClickException(message)


def text(value, limit=2048):
    require(
        isinstance(value, str) and value.strip() and len(value) <= limit and value.isprintable(),
        f"Expected nonempty single-line text of at most {limit} characters.",
    )
    require(
        not redact(value.encode())[1]
        and not re.search(
            r"\b(?:password|passphrase|passwd|secret|api[ _-]?key|token)\s*(?:=|:|is\s+)",
            value,
            re.I,
        ),
        "Remove credentials before sharing.",
    )
    return value


def actor(value):
    name = text(value, 80)
    require(re.fullmatch(r"[\w][\w.-]*", name), "Invalid agent label.")
    return name
