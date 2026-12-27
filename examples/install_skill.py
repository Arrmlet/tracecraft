"""Install, update or remove a local Tracecraft skill for Hermes or OpenClaw."""

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "tracecraft"
GATES = {
    "hermes": {"requires_toolsets": ["terminal"]},
    "openclaw": {"requires": {"bins": ["tracecraft"]}},
}


def render(host: str) -> bytes:
    skill = (PLUGIN / "skills/tracecraft/SKILL.md").read_text(encoding="utf-8")
    header, body = skill.split("\n---\n", 1)
    version = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))["version"]
    metadata = json.dumps({host: GATES[host]})
    content = f"{header}\nversion: {version}\nmetadata: {metadata}\n---\n{body}"
    # Keep the receipt inside the single copied file. This detects local edits
    # across releases without a registry or changes to the host's settings.
    return receipt(host, content.encode()) + content.removeprefix("---\n").encode()


def receipt(host: str, content: bytes) -> bytes:
    digest = hashlib.sha256(content).hexdigest()
    return f"---\n# tracecraft-managed-v1 {host} {digest}\n".encode()


def check_unique(skills: Path, target: Path):
    # Hermes can silently prefer a category-level copy with the same name.
    for other in skills.rglob("SKILL.md"):
        if other == target or other.is_symlink() or not other.is_file():
            continue
        with other.open("rb") as stream:
            header = stream.read(4096).decode("utf-8", errors="replace")
        header = header.replace("\r\n", "\n").partition("\n---\n")[0]
        if other.parent.name == "tracecraft" or (
            header.startswith("---\n")
            and re.search(r"""^name:[ \t]*["']?tracecraft["']?[ \t]*(?:#.*)?$""", header, re.M)
        ):
            raise ValueError(f"Another Tracecraft skill exists at {other}. Keep one installation.")


def apply(host: str, target: Path, action: str, content: bytes):
    folder = target.parent
    if folder.is_symlink() or target.is_symlink():
        raise ValueError(f"Refusing to modify a symlink at {target}")
    if action != "uninstall":
        check_unique(folder.parent, target)

    if not folder.exists():
        if action == "uninstall":
            return "Already absent"
        if action != "install":
            raise ValueError("No installation found. Use --install first.")
        folder.mkdir(parents=True)
        with target.open("xb") as stream:
            stream.write(content)
        return "Installed"

    if not target.is_file():
        raise ValueError(f"Review the existing directory at {folder} before installing.")
    current = target.read_bytes()
    if action != "uninstall" and current == content:
        return "Already current"
    if action == "install":
        raise ValueError(f"Skill already exists at {folder}. Review it before --update.")

    # Never replace edits, a standalone skill, or a different host's adapter.
    original = b"---\n" + current.split(b"\n", 2)[-1]
    if not current.startswith(receipt(host, original)):
        raise ValueError(f"Edited or unmanaged skill at {target}. Preserving local files.")

    if action == "uninstall":
        target.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()
        return "Removed"

    stream = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    try:
        with stream:
            stream.write(content)
        if target.is_symlink() or target.read_bytes() != current:
            raise ValueError(f"Skill changed during update at {target}. Please review.")
        Path(stream.name).replace(target)
    finally:
        Path(stream.name).unlink(missing_ok=True)
    return "Updated"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=GATES)
    parser.add_argument("--skills-dir", required=True, type=Path, help="Absolute host skills root")
    actions = parser.add_mutually_exclusive_group()
    for action, help_text in [
        ("install", "Create the skill. Without an action, preview only."),
        ("update", "Replace an unedited managed skill with this checkout's version."),
        ("uninstall", "Remove only this host's unedited managed skill."),
    ]:
        actions.add_argument(
            f"--{action}",
            action="store_const",
            const=action,
            dest="action",
            help=help_text,
        )
    args = parser.parse_args()
    if not args.skills_dir.is_absolute():
        parser.error("--skills-dir must be an absolute path")
    try:
        root = args.skills_dir.resolve()
        if root.parent == root:
            parser.error("--skills-dir must be a skills directory, not the filesystem root")
        target = root / "tracecraft" / "SKILL.md"
        content = render(args.host)
        if not args.action:
            print(f"Preview for {target}\n\n{content.decode()}", end="")
            return
        status = apply(args.host, target, args.action, content)
        print(f"{status} {target}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
