"""Exercise the local preview packager without a build backend, network or host CLI."""

import runpy
import shutil
import stat
import tomllib
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def preview(tmp_path):
    # Run the real builder against a disposable source tree, including its one alias.
    script = tmp_path / "scripts/build_preview.py"
    script.parent.mkdir()
    shutil.copyfile(ROOT / "scripts/build_preview.py", script)
    builder = SimpleNamespace(**runpy.run_path(str(script)))
    sources = [f"sdk/{name}" for name in builder.SOURCES]
    for name in [*builder.FILES, *sources, "scripts/START-HERE.md"]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    (tmp_path / builder.HERMES).symlink_to(f"../../{builder.PORTABLE}")
    return builder


def make_wheel(preview, *, bad_version=False, bad_license=False):
    version = tomllib.loads((preview.ROOT / "sdk/pyproject.toml").read_text())["project"]["version"]
    path = preview.ROOT / f"tracecraft_ai-{version}-py3-none-any.whl"
    info = f"tracecraft_ai-{version}.dist-info"
    with ZipFile(path, "w") as wheel:
        for name in preview.SOURCES:
            wheel.write(preview.ROOT / "sdk" / name, name)
        for name in ("WHEEL", "RECORD", "entry_points.txt", "top_level.txt"):
            wheel.writestr(f"{info}/{name}", "")
        declared = "0.0.0" if bad_version else version
        wheel.writestr(f"{info}/METADATA", f"Name: tracecraft-ai\nVersion: {declared}\n")
        license_text = b"wrong" if bad_license else (preview.ROOT / "LICENSE").read_bytes()
        wheel.writestr(f"{info}/licenses/LICENSE", license_text)
    return path


def test_repeatable_preview_excludes_unreviewed_files(preview, tmp_path):
    wheel = make_wheel(preview)
    output = tmp_path / "local release.zip"
    preview.build(wheel, output)
    original = output.read_bytes()
    for name in (
        ".tracecraft.json",
        "sdk/.env",
        "plugins/tracecraft/.mcp.json",
        "plugins/tracecraft/skills/unreviewed/SKILL.md",
    ):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("private test marker")
    preview.build(wheel, output)
    assert output.read_bytes() == original
    with ZipFile(output) as bundle:
        prefix = f"tracecraft-{wheel.name.split('-')[1]}/"
        assert all(stat.S_ISREG(item.external_attr >> 16) for item in bundle.infolist())
        assert bundle.read(prefix + preview.HERMES) == bundle.read(prefix + preview.PORTABLE)
        assert bundle.read(prefix + wheel.name) == wheel.read_bytes()
        guide = bundle.read(prefix + "README.md")
        assert guide == bundle.read(prefix + "START-HERE.md")
        assert wheel.name.encode() in guide


@pytest.mark.parametrize(
    "drift, reason",
    [
        ("version", "metadata"),
        ("license", "license"),
        ("credentials", "contents"),
        ("source", "Rebuild wheel"),
        ("alias", "symlink"),
    ],
)
def test_preview_rejects_drift_without_replacing_output(preview, tmp_path, drift, reason):
    wheel = make_wheel(preview, bad_version=drift == "version", bad_license=drift == "license")
    if drift == "credentials":
        with ZipFile(wheel, "a") as archive:
            archive.writestr("tracecraft/.tracecraft.json", "private test marker")
    elif drift == "source":
        (tmp_path / "sdk/tracecraft/cli/mcp.py").write_text("# Changed after build")
    elif drift == "alias":
        alias = tmp_path / preview.HERMES
        alias.unlink()
        alias.symlink_to("../../.tracecraft.json")
    output = tmp_path / "preview.zip"
    output.write_bytes(b"previous preview")
    with pytest.raises(ValueError, match=reason):
        preview.build(wheel, output)
    assert output.read_bytes() == b"previous preview"
