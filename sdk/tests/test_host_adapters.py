"""Lifecycle of the optional standalone host skills, without a client or credentials."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "reviewed checkout"
    (root / "examples").mkdir(parents=True)
    shutil.copy(ROOT / "examples/install_skill.py", root / "examples")
    shutil.copytree(ROOT / "plugins/tracecraft", root / "plugins/tracecraft")
    return root


def run(checkout, host, skills, *args, success=True):
    result = subprocess.run(
        [
            sys.executable,
            str(checkout / "examples/install_skill.py"),
            host,
            "--skills-dir",
            str(skills),
            *args,
        ],
        text=True,
        capture_output=True,
    )
    assert result.returncode == (0 if success else 2), result
    return result.stdout if success else result.stderr


@pytest.mark.parametrize("host", ["hermes", "openclaw"])
def test_managed_lifecycle(checkout, host, tmp_path):
    skills = tmp_path / "my profile" / "skills"
    path = skills / "tracecraft/SKILL.md"
    source = checkout / "plugins/tracecraft/skills/tracecraft/SKILL.md"
    assert "Installed" in run(checkout, host, skills, "--install")
    stat = path.stat()
    assert "Already current" in run(checkout, host, skills, "--install")
    assert path.stat().st_mtime_ns == stat.st_mtime_ns

    with source.open("a", encoding="utf-8") as f:
        f.write("\nAdditional instructions\n")
    run(checkout, host, skills, "--install", success=False)
    assert "Additional instructions" not in path.read_text(encoding="utf-8")
    assert "Updated" in run(checkout, host, skills, "--update")
    assert "Additional instructions" in path.read_text(encoding="utf-8")
    assert "Already current" in run(checkout, host, skills, "--update")
    assert "Removed" in run(checkout, host, skills, "--uninstall")
    assert not path.parent.exists()
    assert "Already absent" in run(checkout, host, skills, "--uninstall")


@pytest.mark.parametrize("action", ["--update", "--uninstall"])
def test_edits_wrong_host_and_symlinks_survive(checkout, tmp_path, action):
    skills = tmp_path / "skills"
    path = skills / "tracecraft/SKILL.md"
    run(checkout, "hermes", skills, "--install")
    original = path.read_bytes()
    run(checkout, "openclaw", skills, action, success=False)
    assert path.read_bytes() == original

    modified = original + b"\nLocal customization"
    path.write_bytes(modified)
    run(checkout, "hermes", skills, action, success=False)
    assert path.read_bytes() == modified

    unrelated = tmp_path / "personal"
    path.parent.rename(unrelated)
    path.parent.symlink_to(unrelated, target_is_directory=True)
    run(checkout, "hermes", skills, action, success=False)
    assert path.read_bytes() == modified
    assert path.parent.is_symlink()


def test_uninstall_leaves_siblings(checkout, tmp_path):
    skills = tmp_path / "skills"
    run(checkout, "openclaw", skills, "--install")
    other = skills / "tracecraft/notes.txt"
    other.write_text("my notes", encoding="utf-8")
    run(checkout, "openclaw", skills, "--uninstall")
    assert other.read_text(encoding="utf-8") == "my notes"
    assert not (other.parent / "SKILL.md").exists()


@pytest.mark.parametrize("folder", ["group/tracecraft", "older-copy"])
def test_duplicate_discovery(checkout, tmp_path, folder):
    skills = tmp_path / "skills"
    other = skills / folder / "SKILL.md"
    other.parent.mkdir(parents=True)
    other.write_text('---\nname: "tracecraft"\n---\nExisting', encoding="utf-8")
    assert str(other) in run(checkout, "hermes", skills, "--install", success=False)
    assert not (skills / "tracecraft").exists()
