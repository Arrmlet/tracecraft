"""Exercise a synthetic cross-client handoff against a disposable local MinIO container.

Run with a Python 3.11+ environment containing tracecraft-ai. Requires the
local minio/minio:latest image. No host mounts, existing bucket or user config.
"""

import argparse
import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import boto3
from http.client import HTTPException, HTTPConnection
from mcp import Client
from mcp.client.stdio import StdioServerParameters


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


async def check_tools(root, profile):
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-I",
            "-m",
            "tracecraft.cli",
            "mcp",
            "--profile",
            str(profile),
            "--root",
            str(root),
            "--step",
            "api",
            "--memory-key",
            "api.units",
        ],
        cwd=root,
        env={
            "HOME": str(profile.parent),
            "AWS_DEFAULT_REGION": "us-east-1",
            "TRACECRAFT_AGENT": "ignored",
            "AWS_EC2_METADATA_DISABLED": "true",
        },
    )
    async with Client(params, read_timeout_seconds=15) as client:
        result = await client.call_tool("tracecraft_context", {"step": "api"})
        index = result.structured_content["steps"][0]
        note = await client.call_tool("tracecraft_read", {"ref": index["handoff_ref"]})
        check(
            note.structured_content["handoff"]["next_action"] == "Test checkout",
            "MCP handoff",
        )
        value = await client.call_tool("tracecraft_read", {"ref": index["facts"][0]["ref"]})
        fact = value.structured_content["fact"]
        check(
            fact["state"] == "changed_since_handoff" and fact["value"] == "cents",
            "MCP fact",
        )
        denied = await client.call_tool("tracecraft_context", {"step": "other"})
        check(denied.structured_content == {"error": "context_unavailable"}, "MCP scope")


def exercise(base, endpoint, user, secret):
    bucket = "tracecraft-smoke"
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id=user,
        aws_secret_access_key=secret,
    )
    for _ in range(50):
        conn = HTTPConnection(endpoint.removeprefix("http://"), timeout=1)
        try:
            conn.request("GET", "/minio/health/ready")
            if conn.getresponse().status == 200:
                break
        except (HTTPException, OSError):
            pass
        finally:
            conn.close()
        time.sleep(0.2)
    else:
        raise RuntimeError("Local MinIO failed to start")
    client.create_bucket(Bucket=bucket)
    root = base / "checkout"
    root.mkdir()
    cfg = {
        "backend": "s3",
        "endpoint": endpoint,
        "bucket": bucket,
        "project": "shop",
        "agent_id": "reviewer",
        "access_key": user,
        "secret_key": secret,
    }
    profile = base / "demo.json"
    profile.write_text(json.dumps(cfg))
    profile.chmod(0o600)
    (root / ".tracecraft.json").write_text("{}")

    def cli(actor, *args, must_pass=True):
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "tracecraft.cli", *args],
            cwd=root,
            env={
                "HOME": str(base),
                "PATH": os.environ["PATH"],
                "AWS_DEFAULT_REGION": "us-east-1",
                "TRACECRAFT_CONFIG": str(profile),
                "TRACECRAFT_AGENT": actor,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        if must_pass:
            check(proc.returncode == 0, f"{actor} failed {args[:2]}: {proc.stderr}")
        return proc

    cli("author", "claim", "api")
    cli("author", "memory", "set", "api.units", "dollars")
    cli(
        "author",
        "complete",
        "api",
        "--to",
        "reviewer",
        "--next-action",
        "Test checkout",
        "--memory-key",
        "api.units",
    )
    cli("author", "memory", "set", "api.units", "cents", "--source", "contract.json")
    cli("author", "send", "reviewer", "Still unread")

    def objects():
        return {r["Key"]: r["ETag"] for r in client.list_objects_v2(Bucket=bucket)["Contents"]}

    before = objects()
    row = json.loads(cli("reviewer", "context", "--step", "api", "--json").stdout)
    check(row["memory"][0]["state"] == "changed_since_handoff", "CLI fact")
    asyncio.run(check_tools(root, profile))
    check(before == objects(), "Unexpected storage change")
    check("Still unread" in cli("reviewer", "inbox", "--new").stdout, "Mailbox consumed")
    print("OK: fresh CLI + stdio MCP saw correction, restricted scope and preserved unread state")

    ready = Barrier(2)

    def claim(agent):
        ready.wait(timeout=5)
        return agent, cli(agent, "claim", "check-client", must_pass=False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["reviewer", "helper"]))
    winners = [a for a, p in results if p.returncode == 0]
    denied = [p for _, p in results if p.returncode == 1 and "already claimed" in p.stderr]
    check(
        len(winners) == len(denied) == 1,
        "Expected one winner and one conditional rejection",
    )
    stored = client.get_object(Bucket=bucket, Key="shop/steps/check-client/claim.json")
    check(
        json.loads(stored["Body"].read())["agent"] == winners[0],
        "Stored owner mismatch",
    )
    print(f"OK: 2 independent clients, one conditional rejection, stored owner = {winners[0]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, default=Path("/var/run/docker.sock"))
    args = parser.parse_args()
    if not args.socket.is_socket():
        parser.error("Specify a local Docker socket with --socket")
    user = "tracecraft-local"
    secret = secrets.token_urlsafe(24)

    def docker(*command):
        return subprocess.check_output(
            ["docker", "--host", f"unix://{args.socket}", *command],
            env={**os.environ, "MINIO_ROOT_USER": user, "MINIO_ROOT_PASSWORD": secret},
            text=True,
        ).strip()

    container = docker(
        "run",
        "--pull=never",
        "--rm",
        "--detach",
        "--publish",
        "127.0.0.1::9000",
        "-e",
        "MINIO_ROOT_USER",
        "-e",
        "MINIO_ROOT_PASSWORD",
        "minio/minio:latest",
        "server",
        "/data",
    )
    try:
        address = docker("port", container, "9000/tcp")
        check(
            address.startswith("127.0.0.1:") and address[10:].isdigit(),
            "Unexpected Docker binding",
        )
        with tempfile.TemporaryDirectory(prefix="tracecraft-smoke-") as tmp:
            exercise(Path(tmp).resolve(), f"http://{address}", user, secret)
    finally:
        docker("stop", "--time", "2", container)


if __name__ == "__main__":
    main()
