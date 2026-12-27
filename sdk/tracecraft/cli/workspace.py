"""Single-user, loopback-only UI. No external assets or ambient browser cookies."""

from __future__ import annotations

import json
import secrets
import signal
import tempfile
import webbrowser
from contextlib import ExitStack, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, current_thread, main_thread

import click

from tracecraft import library, tasks, threads
from tracecraft.knowledge import consolidate
from tracecraft.store import get_store
from tracecraft.validation import require


def _evidence(data):
    refs = data.get("evidence", [])
    require(isinstance(refs, list), "Expected a list of evidence references.")
    return refs


def _interrupt_live_workspace(signum, frame):
    # Let the server unwind through ExitStack so detached CLI processes stop too.
    raise KeyboardInterrupt


def dispatch(store, cfg, data, live=None):
    """Route an explicit set of operations. Never take storage paths or identity from JS."""
    agent = cfg["agent_id"]
    action = data["action"]
    if action == "team_list":
        # One project listing. Only follow dependencies and decision pins on expansion.
        fields = ("task", "status", "next_agent", "depends_on", "head")
        return {"items": [{k: row[k] for k in fields} for row in tasks.iter_tasks(store)]}
    if action == "team_task":
        row = tasks.show(store, data["id"])
        require(row["head"] == data["head"], "Task changed. Refresh the team list.")
        fields = ("brief", "assignee", "reviewer", "blocked_by", "changed_keys", "revision_check")
        detail = {k: row[k] for k in fields if k in row}
        if "submission" in row:
            sub = row["submission"]
            detail["submission"] = {
                k: sub[k] for k in ("id", "revision", "note", "evidence") if k in sub
            }
        if "review" in row:
            detail["review"] = row["review"]["note"]
        return detail
    if action in ("resume_list", "resume"):
        from tracecraft import resume

        if action == "resume_list":
            return resume.list_work(store, cfg)
        return resume.inspect_work(
            store, cfg, kind=data["kind"], id=data["id"], budget=data.get("budget", 768)
        )
    if action in ("live_start", "live_status", "live_stop"):
        require(live is not None, "Live discussions are disabled. Launch with --live.")
        if action == "live_start":
            return live.start(data["id"], data["head"], data["turns"], data["first"])
        if action == "live_stop":
            return live.stop(data["id"])
        return live.status(data["id"])
    if live and action in ("reply", "resolve"):
        require(live.active != data["id"], "Stop the live exchange before editing this thread.")
    if action == "home":
        try:
            decisions, warnings = consolidate(store, overview=True)
        except (click.ClickException, ValueError, TypeError, RecursionError):
            decisions, warnings = (
                [],
                [
                    {
                        "key": "Memory",
                        "reason": "Could not verify project memory. Refresh before resolving.",
                    }
                ],
            )
        summaries = threads.list_threads(store, agent, warnings=warnings)
        return {
            "agent": agent,
            "demo": isinstance(cfg.get("_demo_dir"), Path),
            "live": live is not None,
            "active_thread": live.active if live else None,
            "backend": cfg.get("backend", "s3"),
            "project": cfg["project"],
            "threads": summaries,
            "decisions": decisions,
            "warnings": warnings,
        }
    if action == "show":
        return threads.show(store, agent, data["id"])
    if action == "create":
        row = threads.create(
            store,
            cfg,
            mode=data["mode"],
            subject=data["subject"],
            participants=data["participants"],
            budget=data["budget"],
            body=data["body"],
            evidence=_evidence(data),
        )
        return threads.show(store, agent, row["id"])
    if action == "reply":
        threads.reply(
            store, cfg, data["id"], head=data["head"], body=data["body"], evidence=_evidence(data)
        )
        return threads.show(store, agent, data["id"])
    if action == "resolve":
        return threads.resolve(
            store,
            cfg,
            data["id"],
            key=data["key"],
            value=data["value"],
            head=data["head"],
            replace=data.get("replace", False),
            version=data.get("version"),
        )
    if action == "impact":
        return tasks.impact(store, data["key"])
    if action == "index":
        return library.index(store, cfg)
    if action == "search":
        return {"results": library.search(cfg, data["query"], limit=30)}
    if action == "lookup":
        return {"results": library.lookup(cfg, data["ref"], context=1)}
    raise ValueError("Unknown workspace action")


def make_server(store, cfg, port=0, *, live=None, personal=None):
    if personal is not None and live is not None:
        raise ValueError("Personal library cannot run live agents.")
    # A project workspace, including a disposable demo, can never enumerate this
    # machine. Only the dedicated local application receives that capability.
    if personal is None:
        from tracecraft.workspace_ui import HTML, CSS, JS
    else:
        from tracecraft.personal_ui import HTML, CSS, JS

    token = secrets.token_urlsafe(32)
    lock = Lock()
    assets = {
        "/": ("text/html", HTML),
        "/app.js": ("text/javascript", JS),
        "/style.css": ("text/css", CSS),
    }

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def log_message(self, *args):
            # No request logging, even for malformed paths.
            pass

        def _send(self, status, body, mime="application/json"):
            raw = (json.dumps(body) if mime == "application/json" else body).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{mime}; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'self'; script-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'",
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.headers.get("Host") != host or self.path not in assets:
                return self._send(404, {"error": "Not found"})
            mime, body = assets[self.path]
            self._send(200, body, mime)

        def do_POST(self):
            if (
                self.path != "/api"
                or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
                or not secrets.compare_digest(
                    self.headers.get("X-Tracecraft", "").encode(), token.encode()
                )
            ):
                return self._send(403, {"error": "Open the private URL printed by Tracecraft."})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    return self._send(413, {"error": "Expected up to 64 KiB of JSON."})
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError
                # These two operations use only the runner's own mutex. Never
                # queue cancellation behind an archive refresh or storage read.
                control = personal is None and data.get("action") in ("live_stop", "live_status")
                with nullcontext() if control else lock:
                    result = (
                        personal.api(data)
                        if personal is not None
                        else dispatch(store, cfg, data, live=live)
                    )
            except click.ClickException as exc:
                message = str(exc)
                if message.startswith(("HF ", "S3 ", "Library operation failed", "Local ")):
                    message = (
                        "Storage unavailable. Check the project configuration and permissions."
                    )
                return self._send(409, {"error": message})
            except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
                return self._send(400, {"error": "Invalid request or stored record."})
            except Exception:
                return self._send(
                    500, {"error": "Could not verify storage. Refresh before retrying."}
                )
            self._send(200, result)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    host = f"127.0.0.1:{server.server_port}"
    return server, f"http://{host}/#token={token}"


def demo_project(root):
    """Disposable synthetic threads with a local index scoped to this temporary tree."""
    from tracecraft.demo import AFTER
    from tracecraft.local import Local
    from tracecraft.mirror import upload_part
    from tracecraft.records import finish, remember

    cfg = dict(
        agent_id="alex",
        project="Tracecraft demo",
        backend="local",
        bucket=str(root / "data"),
        _demo_dir=root,
    )
    store = Local(cfg["bucket"], cfg["project"])
    store.ensure_bucket()

    def seed(name, mode, subject, body, evidence, replies, decision=None, previous=None):
        row = threads.create(
            store,
            cfg,
            name=name,
            mode=mode,
            subject=subject,
            body=body,
            evidence=[evidence],
            participants=[a for a, _, _ in replies],
        )
        for who, answer, ref in replies:
            row = threads.reply(
                store, dict(cfg, agent_id=who), name, body=answer, head=row["head"], evidence=[ref]
            )
        if decision:
            threads.resolve(
                store,
                cfg,
                name,
                key=decision[0],
                value=decision[1],
                head=row["head"],
                replace=previous is not None,
                version=previous,
            )

    seed(
        "retention",
        "ask",
        "How long do we keep raw sessions?",
        "Which retention policy did we agree on for local archives?",
        "docs/privacy.md",
        [
            (
                "hermes",
                "Session deletion stays under the user's control.",
                "docs/privacy.md#retention",
            )
        ],
        ("archive.retention", "Keep local sessions until the owner removes them."),
    )
    # Pin a real older decision so Resume can explain why this proposal is stale.
    remember(store, "codex", "api.units", "Use decimal dollars.", version="original")
    finish(
        store,
        "api",
        "codex",
        state="complete",
        note="The old checkout client sends dollars.",
        next_agent=cfg["agent_id"],
        next_action="Keep sending decimal dollars.",
        memory_keys=["api.units"],
        revision=AFTER,
    )
    seed(
        "review-api",
        "review",
        "Review the checkout contract",
        "Check the currency unit before we update the client.",
        "src/checkout.py",
        [
            (
                "codex",
                "The API expects cents. The old client still sends dollars.",
                "tests/test_price.py",
            )
        ],
        ("api.units", "Send integer cents for USD."),
        previous="original",
    )
    finish(
        store,
        "search",
        "hermes",
        state="complete",
        note="The local archive is indexed.",
        next_agent=cfg["agent_id"],
        next_action="Check that the September search result opens at line 2.",
        memory_keys=["archive.retention"],
        revision=AFTER,
    )
    tasks.advance(
        store,
        cfg,
        "contract",
        "assigned",
        assignee="codex",
        reviewer="claude",
        brief="Verify the checkout contract.",
        depends_on=[],
    )
    tasks.advance(
        store,
        dict(cfg, agent_id="hermes"),
        "client",
        "assigned",
        assignee=cfg["agent_id"],
        reviewer="codex",
        brief="Update the checkout client.",
        depends_on=["contract"],
    )
    seed(
        "snapshots",
        "ask",
        "Recover a missing snapshot",
        "Can we reconstruct last week's run from the committed parts?",
        "sessions/run-42",
        [("claude", "Part 3 is missing. We can recover the first two parts.", "log:recovery-42")],
    )
    seed(
        "imports",
        "review",
        "Check transcript privacy",
        "Review the proposed bulk import. Which fields should we exclude?",
        "docs/imports.md",
        [
            (
                "hermes",
                "Constraint [import.scope]: Keep tool outputs out of the search index.",
                "tests/test_import.py",
            )
        ],
    )
    seed(
        "storage",
        "discuss",
        "Choosing a local search index",
        "Should we use SQLite for full-text search? Check what happened in our last experiment before we decide.",
        "notes/architecture.md",
        [
            (
                "claude",
                "Our first prototype hit write contention during concurrent imports. We kept the benchmark in the September archive.",
                "session:claude-code/september#L2",
            ),
            (
                "codex",
                "I reran the import with one writer. Readers could still search while new messages arrived.",
                "benchmarks/search.py",
            ),
            (
                "hermes",
                "Decision [search.index]: Use SQLite FTS5 for local search and keep the original transcripts in storage.",
                "docs/storage.md",
            ),
        ],
    )
    # These are real records in a disposable store. Opening a citation or checking
    # impact follows exactly the same code as in a configured workspace.
    prefix = "sessions/claude-code/september/"
    content = b"".join(
        (json.dumps({"type": role, "message": {"role": role, "content": body}}) + "\n").encode()
        for role, body in [
            ("user", "Can we import several archives at once?"),
            (
                "assistant",
                "The second SQLite writer timed out. Try one import queue and concurrent readers.",
            ),
        ]
    )
    part = upload_part(store, prefix, 0, content)
    store.put_json(
        prefix + "meta.json",
        dict(
            harness="claude-code",
            session_id="september",
            parts=[dict(part, cursor_range=[0, len(content)])],
        ),
    )
    finish(
        store,
        "checkout",
        "codex",
        state="complete",
        note="Amounts now use cents.",
        next_agent="claude",
        next_action="Review the client.",
        memory_keys=["api.units"],
    )
    library.index(store, cfg)
    return store, cfg


@click.command()
@click.option(
    "--live",
    "enable_live",
    is_flag=True,
    help="Allow owner-started Claude Code and Codex turns in a private local project.",
)
@click.option(
    "--local-dir",
    type=click.Path(path_type=Path, file_okay=False),
    help="Start a persistent local workspace here as you, without loading a profile.",
)
@click.option("--demo", is_flag=True, help="Use disposable examples without loading any profiles.")
@click.option(
    "--port",
    type=click.IntRange(0, 65535),
    default=0,
    help="Loopback port. Default picks an available port.",
)
@click.option("--open", "launch", is_flag=True, help="Open the private URL in your browser.")
def workspace(demo, port, launch, enable_live, local_dir):
    """Browse a project, search local history, participate and confirm decisions."""
    if demo and (enable_live or local_dir):
        raise click.UsageError(
            "--demo uses synthetic records. Choose a separate local workspace for live models."
        )
    with ExitStack() as stack:
        if demo:
            tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix="tracecraft-workspace-"))
            store, cfg = demo_project(Path(tmp))
            click.echo("Synthetic demo. Changes disappear when the server stops.")
        elif local_dir:
            from tracecraft.local import Local

            store = Local(local_dir.expanduser().absolute(), "Conversations")
            store.ensure_bucket()
            cfg = dict(backend="local", agent_id="you", project=store.project, bucket=store.bucket)
        else:
            store, cfg = get_store()
        live = None
        if enable_live:
            from tracecraft.live import LiveRuns

            live = LiveRuns(store, cfg)
            stack.callback(live.close)
            click.echo(
                "Live discussions enabled. Each run shares the selected thread with the providers and uses your CLI login allowances."
            )
        server, url = make_server(store, cfg, port, live=live)
        stack.enter_context(server)
        click.echo("Private workspace link grants project access. Keep it local. Ctrl+C to stop.")
        click.echo(url)
        if launch:
            webbrowser.open(url)
        try:
            if live and current_thread() is main_thread():
                for sig in (signal.SIGTERM, signal.SIGHUP):
                    old_handler = signal.signal(sig, _interrupt_live_workspace)
                    stack.callback(signal.signal, sig, old_handler)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
