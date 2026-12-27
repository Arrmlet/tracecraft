"""Offline demonstration. The only data lives in a disposable synthetic project."""

import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import click

from tracecraft.context import detailed_step
from tracecraft.records import acquire, finish, remember
from tracecraft.s3 import PreconditionFailed

# Deliberately different synthetic revisions. No local Git state enters the fixture.
BEFORE = {"revision": "a" * 40, "dirty": False}
AFTER = {"revision": "b" * 40, "dirty": False}


class DemoStore:
    """Private fixture with file-based conditional creation. Only fixed demo keys."""

    def __init__(self, root):
        self.root = root

    def get_json(self, key):
        try:
            return json.loads((self.root / key).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def put_json(self, key, doc, if_none_match=False):
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with dest.open("x" if if_none_match else "w", encoding="utf-8") as writer:
                json.dump(doc, writer)
        except FileExistsError as exc:
            raise PreconditionFailed(key) from exc


def seed_fixture(root):
    store = DemoStore(root)
    acquire(store, "api", "author")
    remember(store, "author", "api.units", "dollars", source="draft contract", revision=BEFORE)
    finish(
        store,
        "api",
        "author",
        state="complete",
        note="API shipped. The old plan still lists it as pending.",
        next_agent="reviewer",
        next_action="Check the checkout client against the published API contract.",
        memory_keys=["api.units"],
        revision=BEFORE,
    )
    remember(store, "maintainer", "api.units", "cents", source="contract.json", revision=AFTER)
    (root / "contract.json").write_text('{"units":"cents"}', encoding="utf-8")
    return store


def _race(root):
    ready = Barrier(2)

    def attempt(name):
        ready.wait(timeout=5)
        try:
            acquire(DemoStore(root), "check-client", name)
            return name
        except PreconditionFailed:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [name for name in pool.map(attempt, ("reviewer", "helper")) if name]
    recorded = DemoStore(root).get_json("steps/check-client/claim.json")["agent"]
    if winners != [recorded]:
        raise click.ClickException("Unexpected claim outcome, see the local fixture.")
    return recorded


@click.command()
@click.option("--json", "as_json", is_flag=True, help="Return machine-readable results.")
@click.option("--interactive", is_flag=True, help="Pause at the two decisions.")
def demo(as_json, interactive):
    """Run a synthetic handoff, a correction and two competing clients offline."""
    if as_json and interactive:
        raise click.UsageError("Choose --json or --interactive.")
    with tempfile.TemporaryDirectory(prefix="tracecraft-demo-") as tmp:
        root = Path(tmp)
        seed_fixture(root)
        if not as_json:
            click.echo("Tracecraft | Offline demo · synthetic records · no credentials")
            click.echo("\n1  Return after 126 days. The old plan says to ship the API.")
            if interactive:
                click.pause("Read the saved handoff? Press any key.")
        row = detailed_step(DemoStore(root), "api", AFTER)
        fact = row["memory"][0]
        evidence = DemoStore(root).get_json("contract.json")
        if not as_json:
            click.echo(
                f"   API status: {row['status']} by {row['owner']}. Revision: {row['revision_check']}."
            )
            click.echo(f"   {row['handoff']['next_action']}")
            click.echo(f"\n2  The decision changed from dollars to {fact['value']}.")
            click.echo(
                f"   Source: {fact['source']} says {evidence['units']}. Verify before editing."
            )
            if interactive:
                click.pause("Race two clients for the new check-client task? Press any key.")
        if fact["state"] != "changed_since_handoff" or fact["value"] != evidence["units"]:
            raise click.ClickException("The synthetic contract and live decision disagree.")
        winner = _race(root)
        if as_json:
            click.echo(
                json.dumps(
                    {
                        "mode": "offline",
                        "context": row,
                        "evidence": evidence,
                        "claim": {
                            "step": "check-client",
                            "attempts": 2,
                            "winners": [winner],
                            "stored_owner": winner,
                        },
                    },
                    indent=2,
                )
            )
        else:
            click.echo(f"\n3  Two clients raced for check-client. Only {winner} won.")
            click.echo("   Local exclusive file creation. The losing client stands down.")
            click.echo("\nNo bucket accessed. The temporary project is discarded on exit.")
