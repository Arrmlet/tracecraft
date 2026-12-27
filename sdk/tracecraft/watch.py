"""Task notifications and opt-in advisory reviews, scoped to the local recipient."""

from __future__ import annotations

import math
import time
from contextlib import closing
from pathlib import Path
from typing import Callable

from tracecraft import live, tasks
from tracecraft.local import Local
from tracecraft.protocol import append_key, is_data_leaf, key_sender, now_iso
from tracecraft.records import fingerprint
from tracecraft.s3 import PreconditionFailed
from tracecraft.validation import actor, require, text


def _journal(cfg):
    # Don't embed credentials, task text or remote URLs in paths. Rotate neither
    # notifications nor reservations when the operator rotates credentials.
    backend = cfg.get("backend", "s3")
    bucket = cfg["bucket"]
    if backend == "local":
        bucket = Local(bucket, cfg["project"]).bucket
    scope = {
        "agent": actor(cfg["agent_id"]),
        "backend": backend,
        "endpoint": (cfg.get("endpoint") or "").rstrip("/") if backend == "s3" else None,
        "bucket": bucket,
        "project": cfg["project"],
    }
    return Local(Path.home() / ".tracecraft" / "watch", fingerprint(scope))


def _reserve(journal, key, record):
    try:
        journal.put_json(key, record, if_none_match=True)
    except PreconditionFailed:
        return False
    return True


def _wait(store, delay):
    """Filesystem events are hints. Always reconcile against the object listing."""
    if isinstance(store, Local) and delay >= 0.1:
        folder = store.path / "tasks"
        if folder.is_dir() and not folder.is_symlink():
            try:
                from watchfiles import watch
            except ImportError:
                pass
            else:
                try:
                    mail = store.path / "messages"
                    paths = [folder]
                    if mail.is_dir() and not mail.is_symlink():
                        paths.append(mail)
                    events = watch(
                        *paths,
                        debounce=75,
                        step=25,
                        rust_timeout=max(1, int(delay * 1000)),
                        yield_on_timeout=True,
                        debug=False,
                    )
                    with closing(events):
                        return "filesystem" if next(events) else "interval"
                except (OSError, RuntimeError, StopIteration):
                    pass
    time.sleep(delay)
    return "interval"


def _target(row, agent):
    if row["status"] == "approved":
        return row["assignee"] == agent
    return row["status"] != "in_progress" and row["next_agent"] == agent


def _checked(store, cfg, row, submission):
    if cfg.get("backend") == "hf":
        require(store.bucket_privacy() is True, "Reviews need a verified private HF bucket.")
    fresh = tasks.show(store, row["task"])
    require(
        fresh["status"] == "submitted"
        and row["head"] == fresh["head"] == fresh["submission"]["id"] == submission
        and fresh["reviewer"] == cfg["agent_id"]
        and not fresh["blocked_by"]
        and not fresh["changed_keys"]
        and fresh["revision_check"] == "matches",
        "Review withheld. Check the exact submission, linked decisions and clean submitted revision.",
    )
    return fresh


def _advice(store, cfg, journal, row, event, provider, model, share, submission):
    # Recheck mutable evidence immediately before reserving. A failure here
    # MUST NOT consume the one allowed launch for this submission.
    require(
        not row["assignee"].startswith("_") and not row["reviewer"].startswith("_"),
        "Use personal identities for advisory reviews. Reserved mailboxes are unavailable.",
    )
    _checked(store, cfg, row, submission)
    key = "reviews/" + submission + ".json"
    receipt = dict(event, provider=provider, requested_model=model, outcome="reserved", usage={})
    if not _reserve(journal, key, receipt):
        return dict(event, outcome="already_reserved")
    try:
        fresh = _checked(store, cfg, row, submission)
    except Exception:
        # No provider has started, so a failed recheck can release the reservation.
        journal.delete(key)
        raise
    # Reservation precedes any model launch and survives a hard kill. Never
    # retry automatically when a prior attempt might already have incurred usage.
    started = time.monotonic()
    receipt.update(started_at=now_iso(), outcome="interrupted")
    try:
        answer = live.review_submission(provider, fresh, model)
        receipt.update(model=answer.get("model"), usage=answer["usage"])
        _checked(store, cfg, row, submission)
        body = text(" ".join(answer["body"].split()))
        if share:
            author = cfg["agent_id"]
            message = {
                "from": author,
                "to": row["assignee"],
                "step": row["task"],
                "advisory_for": event["submission"],
                "message": f"Advisory only · {provider} · submission {event['submission']} · {body}",
                "sent_at": now_iso(),
            }
            store.put_json(append_key(f"messages/{row['assignee']}/", author), message)
        receipt.update(outcome="complete", sent=share)
    except live.PreflightError:
        receipt["outcome"] = "unavailable"
        raise
    except Exception:
        receipt["outcome"] = "failed"
        raise
    finally:
        receipt.update(finished_at=now_iso(), elapsed_ms=round((time.monotonic() - started) * 1000))
        if receipt["outcome"] == "unavailable":
            # Only a proven pre-launch failure is safe to retry.
            journal.delete(key)
        else:
            journal.put_json(key, receipt)
    # No model output or task text in the journal.
    return dict(receipt, advice=body)


def _advisories(store, agent, pending, cache):
    """Check the recent direct mailbox only while awaiting review. Never advance its cursor."""
    prefix = f"messages/{agent}/"
    senders = {row["reviewer"] for row in pending.values()}
    keys = sorted(
        key
        for key in store.list_keys(prefix)
        if key.startswith(prefix)
        and is_data_leaf(key[len(prefix) :])
        and key_sender(key, prefix) in senders
    )[-10:]
    for key in cache.keys() - set(keys):
        del cache[key]
    for key in reversed(keys):
        if key not in cache:
            try:
                mail = store.get_json(key, max_bytes=65536)
            except (ValueError, RecursionError):
                continue
            if not isinstance(mail, dict):
                continue
            # Cache routing metadata only, never the untrusted advice.
            cache[key] = (
                mail.get("from"),
                mail.get("to"),
                mail.get("step"),
                mail.get("advisory_for"),
            )
        author, recipient, task, submission = cache[key]
        if not isinstance(task, str) or task not in pending:
            continue
        row = pending[task]
        if (
            author == key_sender(key, prefix) == row["reviewer"]
            and recipient == agent
            and submission == row["head"]
        ):
            yield row


def _event(row, kind, trigger, scans, start):
    submission = row.get("submission", {})
    return dict(
        event=kind,
        task=row["task"],
        status=row["status"],
        head=row["head"],
        assignee=row["assignee"],
        reviewer=row["reviewer"],
        submission=submission.get("id"),
        revision=submission.get("revision"),
        updated_at=row["updated_at"],
        detected_at=now_iso(),
        trigger=trigger,
        scans=scans,
        wait_ms=round((time.monotonic() - start) * 1000),
    )


def run(
    store,
    cfg: dict,
    *,
    task: str | None,
    once: bool,
    interval: float,
    timeout: float | None,
    provider: str | None,
    model: str | None,
    share: bool,
    emit: Callable[[dict], None],
    submission: str | None = None,
) -> None:
    """Publish current, directed transitions. Only replay history when task keys change."""
    journal = _journal(cfg)
    agent = cfg["agent_id"]
    name = tasks._id(task) if task is not None else None
    require(
        not provider or (name and once and provider in live.PROVIDERS),
        "Choose one task and provider.",
    )
    start = time.monotonic()
    if provider:
        require(submission, "Choose the exact inspected submission ID.")
        # Consent covers one inspected submission. Never wait for a future one.
        row = tasks._load(store, name)
        require(
            row["status"] == "submitted" and row["reviewer"] == agent and row["head"] == submission,
            "Review withheld. Inspect the current submission before requesting advice.",
        )
        event = _event(row, "task", "startup", 1, start)
        emit(_advice(store, cfg, journal, row, event, provider, model, share, submission))
        return
    require(submission is None, "Choose a provider for the submission.")
    prefix = f"tasks/{name}/" if name else "tasks/"
    previous = None
    pending, mail_cache = {}, {}
    trigger = "startup"
    scans = emitted = 0
    while True:
        scans += 1
        keys = sorted(store.list_keys(prefix))
        if keys != previous:
            previous = keys
            pending.clear()
            for row in tasks.iter_tasks(store, keys=keys):
                if name and row["task"] != name:
                    continue
                if row["status"] == "submitted" and row["assignee"] == agent:
                    pending[row["task"]] = row
                    continue
                if not _target(row, agent):
                    continue
                if row["status"] == "assigned" and tasks._blocked(store, row):
                    # A prerequisite can change outside the watched task's prefix.
                    previous = None
                    continue
                event = _event(row, "task", trigger, scans, start)
                event.update(outcome="notified")
                if not _reserve(journal, "notices/" + row["head"] + ".json", event):
                    continue
                emit(event)
                emitted += 1
                if once:
                    return
        if pending:
            for row in _advisories(store, agent, pending, mail_cache):
                del pending[row["task"]]
                event = _event(row, "advisory", trigger, scans, start)
                event.update(outcome="notified")
                if not _reserve(journal, "notices/" + row["head"] + ".json", event):
                    continue
                emit(event)
                emitted += 1
                if once:
                    return
        delay = interval
        if timeout is not None:
            remaining = timeout - (time.monotonic() - start)
            if remaining <= 0:
                if not emitted:
                    emit(dict(event="timeout", scans=scans))
                return
            delay = min(delay, remaining)
        trigger = _wait(store, delay)


def review_usage(cfg: dict) -> dict:
    """Report only known metrics for this local profile. Never infer fees from login type."""
    journal = _journal(cfg)
    runs = []
    totals = {}
    samples = {}
    for key in journal.list_keys("reviews/"):
        entry = journal.get_json(key, max_bytes=16384)
        if entry is None and not journal.exists(key):
            continue  # Concurrent preflight failure.
        require(
            isinstance(entry, dict) and isinstance(entry.get("usage"), dict), "Invalid receipt."
        )
        runs.append(entry)
        for metric, value in entry["usage"].items():
            require(
                type(value) in (int, float) and 0 <= value <= 2**53 and math.isfinite(value),
                "Invalid receipt amount.",
            )
            totals[metric] = totals.get(metric, 0) + value
            samples[metric] = samples.get(metric, 0) + 1
    runs.sort(key=lambda r: r["detected_at"], reverse=True)
    return dict(
        count=len(runs),
        completed=sum(r["outcome"] == "complete" for r in runs),
        totals=totals,
        samples=samples,
        runs=runs,
    )
