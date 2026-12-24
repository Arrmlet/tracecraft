"""Offline plugin and skill checks. Never invoke a model or a Tracecraft callback."""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import click
import pytest

from tracecraft import __version__
from tracecraft.cli import cli

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins/tracecraft"
SKILLS = PLUGIN / "skills"
NAMES = {"tracecraft", "setup", "resume", "remember", "handoff", "team", "replay"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_marketplaces_point_only_to_plugin_package():
    codex = load(ROOT / ".agents/plugins/marketplace.json")
    claude = load(ROOT / ".claude-plugin/marketplace.json")
    assert codex["name"] == claude["name"] == "tracecraft-plugins"
    assert len(codex["plugins"]) == len(claude["plugins"]) == 1
    cc, cx = claude["plugins"][0], codex["plugins"][0]
    assert cc["name"] == cx["name"] == PLUGIN.name
    assert cx["source"] == {"source": "local", "path": cc["source"]}
    assert cc["source"] == "./plugins/tracecraft"  # Never cache the whole working copy.
    assert cx["policy"]["installation"] == "AVAILABLE"


def test_plugin_versions_assets_and_optional_integrations():
    portable = load(PLUGIN / "plugin.json")
    claude = load(PLUGIN / ".claude-plugin/plugin.json")
    assert portable["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    assert portable["version"] == claude["version"] == __version__
    assert portable["name"] == claude["name"] == PLUGIN.name
    extension = portable["extensions"]["com.openai"]
    assert extension["interface"]["logo"] == claude["icon"]
    assert (PLUGIN / claude["icon"]).read_bytes().startswith(b"\x89PNG")
    for manifest in (portable, extension, claude):
        assert not manifest.keys() & {"mcp", "mcpServers", "hooks", "onboardingSkill"}
    assert not {"mcp.json", ".mcp.json", "hooks", ".tracecraft.json"} & {
        path.name for path in PLUGIN.rglob("*")
    }
    assert not any(path.is_symlink() for path in PLUGIN.rglob("*"))


def test_expected_workflows():
    assert {path.parent.name for path in SKILLS.glob("*/SKILL.md")} == NAMES
    legacy = ROOT / "examples/hermes-agent/SKILL.md"
    if legacy.is_symlink():  # Git may use a plain link stub on Windows.
        assert legacy.resolve(strict=True) == SKILLS / "tracecraft/SKILL.md"


def check_cli(line):
    words = shlex.split(line)
    assert words.pop(0) == "tracecraft"
    command = cli
    while isinstance(command, click.Group):
        command = command.commands[words.pop(0)]
    # Click validates options, argument arity and choices here. No invocation.
    with command.make_context(command.name, words):
        pass


@pytest.mark.parametrize("name", sorted(NAMES))
def test_skill_examples_match_the_cli(name):
    # Click validates each capture example against this local, synthetic file.
    Path("reviewed-notes.md").write_text("Decision [api.units]: Use cents.")
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    header, body = text.split("\n---\n", 1)
    assert header.startswith(f"---\nname: {name}\n")
    assert re.search(r"^description: .{1,159}$", header, re.M)
    if name in {"setup", "handoff", "remember", "replay"}:
        assert "disable-model-invocation: true" in header
    assert "allowed-tools" not in header
    assert "!`" not in body  # No dynamic shell expansion in the skill.
    assert "--force" not in body
    lines = re.findall(r"(?:^|`)(tracecraft [^\n`]+)(?:$|`)", body, re.M)
    assert lines
    for line in lines:
        if line.endswith((" --help", " --version")):
            continue
        check_cli(line)


@pytest.mark.parametrize(
    ("host", "gate"),
    [
        ("hermes", {"requires_toolsets": ["terminal"]}),
        ("openclaw", {"requires": {"bins": ["tracecraft"]}}),
    ],
)
def test_native_install_is_opt_in_and_preserves_existing_skills(tmp_path, host, gate):
    target = tmp_path / "skills"
    args = [
        sys.executable,
        str(ROOT / "examples/install_skill.py"),
        host,
        "--skills-dir",
        str(target),
    ]
    subprocess.run(args, check=True, capture_output=True)
    assert not target.exists()
    subprocess.run([*args, "--install"], check=True, capture_output=True)
    path = target / "tracecraft/SKILL.md"
    header, body = path.read_text(encoding="utf-8").split("\n---\n", 1)
    assert json.loads(header.split("metadata: ")[1]) == {host: gate}
    canonical = (SKILLS / "tracecraft/SKILL.md").read_text(encoding="utf-8")
    assert body == canonical.split("\n---\n", 1)[1]
    path.write_text("local changes", encoding="utf-8")
    result = subprocess.run([*args, "--install"], capture_output=True)
    assert result.returncode != 0
    assert path.read_text(encoding="utf-8") == "local changes"
