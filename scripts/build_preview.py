"""Package a reviewed checkout and a prebuilt Tracecraft wheel as a local marketplace.

Run with Python 3.11+ from the repository root, for example:
    python scripts/build_preview.py sdk/dist/*.whl dist/Tracecraft-preview.zip
"""

import argparse
import hashlib
import io
import json
import re
import stat
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = "handoff remember replay resume setup team tracecraft".split()
PLUGIN = "plugins/tracecraft"
MANIFESTS = (f"{PLUGIN}/plugin.json", f"{PLUGIN}/.claude-plugin/plugin.json")
CATALOGS = {
    ".agents/plugins/marketplace.json": {"source": "local", "path": f"./{PLUGIN}"},
    ".claude-plugin/marketplace.json": f"./{PLUGIN}",
}
PORTABLE = f"{PLUGIN}/skills/tracecraft/SKILL.md"
HERMES = "examples/hermes-agent/SKILL.md"

# Never recursively copy a checkout, plugin directory or SDK. Both the ZIP and
# the wheel must exclude local configuration, additional skills and build debris.
FILES = [
    "LICENSE",
    "sdk/LICENSE",
    "sdk/README.md",
    "sdk/pyproject.toml",
    *CATALOGS,
    "benchmarks/recovery_smoke.py",
    "benchmarks/memory_bench.py",
    "benchmarks/test_memory_bench.py",
    "benchmarks/memory_cases.json",
    "benchmarks/memory_holdout.json",
    "benchmarks/capture_smoke.py",
    "benchmarks/watch_smoke.py",
    "docs/workspace.md",
    "docs/personal-library.md",
    "docs/extraction.md",
    "docs/tasks.md",
    "docs/memory-benchmark.md",
    "docs/automatic-memory.md",
    "scripts/verify_install.py",
    "docs/hooks.md",
    "docs/mcp.md",
    "docs/plugins.md",
    "docs/project-memory.md",
    "docs/s3-architecture.md",
    "docs/session-mirror.md",
    "examples/claude-code/CLAUDE.md",
    "examples/hermes-agent/README.md",
    "examples/openclaw/README.md",
    "examples/install_skill.py",
    *MANIFESTS,
    f"{PLUGIN}/README.md",
    f"{PLUGIN}/assets/icon.png",
    *(f"{PLUGIN}/skills/{name}/SKILL.md" for name in SKILLS),
]
MODULES = {
    "": (
        "__init__ config context demo extract hf knowledge library live local local_sources mirror "
        "personal personal_ui protocol t3code "
        "recall recording records redact replay resume s3 store tasks threads validation watch workspace_ui"
    ),
    "cli/": (
        "__init__ __main__ agents artifacts context hooks init_cmd knowledge mcp memory messages "
        "resume session start status steps task team library thread thread_mcp watch workspace"
    ),
    "harness/": "__init__ base claude_code codex hermes openclaw",
}
SOURCES = [
    f"tracecraft/{path}{name}.py" for path, names in MODULES.items() for name in names.split()
]


def read_source(name: str) -> bytes:
    path = ROOT / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f"Expected an ordinary source file with no symlinks: {name}")
    return path.read_bytes()


def check_wheel(data: bytes, files: dict[str, bytes], version: str) -> None:
    info = f"tracecraft_ai-{version}.dist-info"
    expected = set(SOURCES) | {
        f"{info}/{entry}"
        for entry in (
            "METADATA",
            "RECORD",
            "WHEEL",
            "entry_points.txt",
            "top_level.txt",
            "licenses/LICENSE",
        )
    }
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        names = wheel.namelist()
        if len(names) != len(set(names)) or set(names) != expected:
            raise ValueError(
                f"Duplicate or unexpected wheel contents. Check {sorted(set(names) ^ expected)}"
            )
        for entry in wheel.infolist():
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError(f"Symlink in wheel: {entry.filename}")
        metadata = BytesParser().parsebytes(wheel.read(f"{info}/METADATA"), headersonly=True)
        if metadata["Name"] != "tracecraft-ai" or metadata["Version"] != version:
            raise ValueError("Wheel metadata does not match the SDK")
        if wheel.read(f"{info}/licenses/LICENSE") != files["LICENSE"]:
            raise ValueError("Wheel license differs from LICENSE")
        for source in SOURCES:
            if wheel.read(source) != files[f"sdk/{source}"]:
                raise ValueError(f"Rebuild wheel after changing sdk/{source}")


def build(wheel: Path, output: Path) -> None:
    files = {name: read_source(name) for name in FILES}
    files.update({f"sdk/{name}": read_source(f"sdk/{name}") for name in SOURCES})
    # The only checkout symlink is a convenience alias. Use already verified
    # bytes so the preview extracts on systems without symlink support.
    if (ROOT / HERMES).readlink().as_posix() != f"../../{PORTABLE}":
        raise ValueError(f"Unexpected symlink target for {HERMES}")
    files[HERMES] = files[PORTABLE]

    project = tomllib.loads(files["sdk/pyproject.toml"].decode())["project"]
    version = project["version"]
    if project["name"] != "tracecraft-ai" or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected tracecraft-ai with a three-part release version")
    if files["sdk/LICENSE"] != files["LICENSE"]:
        raise ValueError("SDK license differs from LICENSE")
    if (
        f'__version__ = "{version}"'
        not in files["sdk/tracecraft/__init__.py"].decode().splitlines()
    ):
        raise ValueError("SDK __version__ differs from pyproject.toml")
    for name in MANIFESTS:
        manifest = json.loads(files[name])
        if manifest["name"] != "tracecraft" or manifest["version"] != version:
            raise ValueError(f"Check plugin name and version in {name}")
    for name, source in CATALOGS.items():
        catalog = json.loads(files[name])
        plugins = catalog["plugins"]
        if (
            catalog["name"] != "tracecraft-plugins"
            or len(plugins) != 1
            or plugins[0]["name"] != "tracecraft"
            or plugins[0]["source"] != source
        ):
            raise ValueError(f"{name} must point only to ./{PLUGIN}")
    if wheel.name != f"tracecraft_ai-{version}-py3-none-any.whl" or wheel.is_symlink():
        raise ValueError(f"Expected a local tracecraft-ai {version} wheel")
    files[wheel.name] = wheel.read_bytes()
    check_wheel(files[wheel.name], files, version)
    guide = read_source("scripts/START-HERE.md").replace(b"@VERSION@", version.encode())
    files["README.md"] = files["START-HERE.md"] = guide

    if output.suffix.lower() != ".zip":
        raise ValueError("Expected a .zip output path")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Fix ordering, permissions and timestamps for a repeatable archive.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / output.name
        with zipfile.ZipFile(archive, "w") as bundle:
            for name, content in sorted(files.items()):
                entry = zipfile.ZipInfo(f"tracecraft-{version}/{name}")
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o644) << 16
                bundle.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED)
        archive.replace(output)
    print(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        build(args.wheel, args.output)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
