"""Check an installed Tracecraft CLI and its MCP demo without a bucket or model."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "tracecraft@tracecraft-plugins"
VERSION = tomllib.loads((ROOT / "sdk/pyproject.toml").read_text(encoding="utf-8"))["project"][
    "version"
]


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


async def check_server(config, home, env):
    server = StdioServerParameters(**config, cwd=home, env=env)
    async with Client(server, read_timeout_seconds=15) as client:
        tools = (await client.list_tools()).tools
        check(
            {t.name for t in tools} == {"tracecraft_context", "tracecraft_read"}, "Unexpected tools"
        )
        check(
            all(t.annotations and t.annotations.read_only_hint for t in tools),
            "Missing read-only hints",
        )

        async def query(name, **args):
            result = await client.call_tool(name, args)
            check(not result.is_error, f"{name} failed")
            return result.structured_content

        (row,) = (await query("tracecraft_context", step="api"))["steps"]
        check(row["revision_check"] == "changed" and row["status"] == "complete", "Unexpected step")
        handoff = await query("tracecraft_read", ref=row["handoff_ref"])
        check(handoff["handoff"]["next_action"], "Missing next action")
        fact = (await query("tracecraft_read", ref=row["facts"][0]["ref"]))["fact"]
        check(
            fact["state"] == "changed_since_handoff" and fact["value"] == "cents",
            "Missed correction",
        )
        denied = await query("tracecraft_context", step="outside")
        check(denied == {"error": "context_unavailable"}, "Scope check failed")


def verify(home, hosts):
    (home / "tmp").mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "TMPDIR": str(home / "tmp"),
        "CODEX_HOME": str(home / "codex"),
        "CLAUDE_CONFIG_DIR": str(home / "claude"),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "AWS_EC2_METADATA_DISABLED": "true",
    }

    def run(*args):
        return subprocess.check_output(args, cwd=home, env=env, text=True, timeout=60)

    def cli(*args):
        return run(os.path.abspath(sys.executable), "-I", "-m", "tracecraft.cli", *args)

    check(cli("--version").strip().split()[-1] == VERSION, f"Install Tracecraft {VERSION} first")
    race = json.loads(cli("demo", "--json"))["claim"]
    check(race["winners"] == [race["stored_owner"]], "Expected one matching owner")
    print(f"OK  Tracecraft {VERSION}, offline demo and single claim winner")

    if os.name == "posix":
        check("--no-open" in cli("start", "--help"), "Personal library command")
        metadata = json.loads(cli("library", "sources", "--harness", "t3code", "--json"))
        check(metadata == [], "Expected an empty T3 Code history in the temporary home")
        print("OK  Personal library and T3 Code discovery in an empty profile")
        report = json.loads(cli("resume", "--demo", "--json"))
        check(
            report["state"] == "verify"
            and "memory_changed_since_handoff" in report["reasons"]
            and "next_action" not in report
            and "integer cents" in report["brief"]
            and "decimal dollars" not in report["brief"]
            and len(report["brief"].encode()) == report["used"] <= report["budget"] == 768,
            "Expected a bounded brief with the corrected decision and no stale proposal",
        )
        print("OK  Resume detected a changed decision and withheld the stale action")
        overview = json.loads(cli("resume", "--demo", "--overview", "--json"))
        check(
            overview["selection"] == "ambiguous"
            and overview["report"] is None
            and {row["id"] for row in overview["items"]} == {"api", "client", "search"},
            "Expected three assignments and no automatic selection",
        )
        check("--review-with" in cli("watch", "--help"), "Watch command unavailable")
        check("--goal" in cli("team", "start", "--help"), "Team setup unavailable")
        print("OK  Resume overview, team setup and task notifications")

    config = json.loads(cli("mcp", "--demo", "--print-config", "claude-code"))["mcpServers"][
        "tracecraft-demo"
    ]
    codex = tomllib.loads(cli("mcp", "--demo", "--print-config", "codex"))["mcp_servers"][
        "tracecraft-demo"
    ]
    check(
        set(codex.pop("enabled_tools")) == {"tracecraft_context", "tracecraft_read"}, "Codex tools"
    )
    check(config == codex, "Clients launch different commands")
    check(
        config
        == {
            "command": os.path.abspath(sys.executable),
            "args": ["-I", "-m", "tracecraft.cli", "mcp", "--demo"],
        },
        "Expected the isolated demo command",
    )
    asyncio.run(check_server(config, home, env))
    print("OK  Both launch configurations, stdio MCP handoff, corrected units and scope denial")

    for host in dict.fromkeys(hosts):
        (home / host).mkdir(exist_ok=True)
        run(host, "plugin", "marketplace", "add", str(ROOT))
        if host == "claude":
            run(host, "plugin", "install", PLUGIN)
            details = run(host, "plugin", "details", PLUGIN)
            check(
                f"tracecraft {VERSION}" in details and "Skills (7)" in details,
                "Claude plugin inventory",
            )
        else:
            run(host, "plugin", "add", PLUGIN)
            data = json.loads(
                run(host, "plugin", "list", "--marketplace", "tracecraft-plugins", "--json")
            )
            check(
                any(
                    p["pluginId"] == PLUGIN
                    and p["version"] == VERSION
                    and p["installed"]
                    and p["enabled"]
                    for p in data["installed"]
                ),
                "Codex plugin inventory",
            )
        skills = ROOT / "plugins/tracecraft/skills"
        installed = list(
            (home / host).glob(
                f"plugins/cache/tracecraft-plugins/tracecraft/{VERSION}/skills/*/SKILL.md"
            )
        )
        check(
            len(installed) == 7
            and all(
                p.read_bytes() == (skills / p.parent.name / "SKILL.md").read_bytes()
                for p in installed
            ),
            f"{host} cached skill mismatch",
        )
        print(f"OK  {host} fresh plugin install and seven matching skills")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host",
        choices=("claude", "codex"),
        action="append",
        default=[],
        help="Also install in a temporary client profile. Repeat for both hosts.",
    )
    args = parser.parse_args()
    if args.host and os.name != "posix":
        parser.error("Temporary client profiles require a POSIX environment")
    try:
        with tempfile.TemporaryDirectory(prefix="tracecraft check ") as tmp:
            verify(Path(tmp).resolve(), args.host)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Verification failed. {exc}\n")


if __name__ == "__main__":
    main()
