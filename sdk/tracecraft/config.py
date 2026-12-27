"""Config file management for tracecraft CLI."""

import json
import os
import tempfile
from pathlib import Path

import click


def get_config_path() -> Path:
    """An explicit path pins reads. Otherwise prefer a local config over the global one."""
    if "TRACECRAFT_CONFIG" in os.environ:
        path = Path(os.environ["TRACECRAFT_CONFIG"])
        if not path.is_absolute():
            raise click.ClickException("TRACECRAFT_CONFIG must be an absolute path.")
        return path
    local = Path.cwd() / ".tracecraft.json"
    if local.exists():
        return local
    return Path.home() / ".tracecraft" / "config.json"


def get_init_config_path(local: bool = True) -> Path:
    """Where init writes the config — local by default."""
    if "TRACECRAFT_CONFIG" in os.environ:
        return get_config_path()
    if local:
        return Path.cwd() / ".tracecraft.json"
    return Path.home() / ".tracecraft" / "config.json"


def load_config() -> dict:
    ctx = click.get_current_context(silent=True)
    if ctx is not None and "tracecraft.personal" in ctx.meta:
        return ctx.meta["tracecraft.personal"]
    path = get_config_path()
    if not path.exists():
        raise click.ClickException(
            "Config not found. Run 'tracecraft init' in this directory first."
        )
    with open(path) as f:
        cfg = json.load(f)

    # TRACECRAFT_AGENT env var overrides config file agent_id.
    # This lets multiple agents share the same directory/config.
    agent_override = os.environ.get("TRACECRAFT_AGENT")
    if agent_override:
        cfg["agent_id"] = agent_override

    return cfg


def save_config(data: dict, local: bool = True) -> None:
    path = get_init_config_path(local)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Credentials are private from the first byte, even with a permissive umask.
    fd, name = tempfile.mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def private_profile(profile: Path, root: Path) -> dict:
    """Load a trusted integration profile, ignoring cwd config and agent overrides."""
    if (
        os.name != "posix"
        or not profile.is_absolute()
        or profile.resolve(strict=True) != profile
        or profile.is_relative_to(root)
        or not profile.is_file()
    ):
        raise ValueError("Expected an absolute private profile outside the project")
    info = profile.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Profile must be user-owned and private")
    cfg = json.loads(profile.read_bytes())
    # A pinned integration must never silently use credentials from a different
    # account via the provider's environment, local login or metadata service.
    required = ("backend", "project", "bucket", "agent_id")
    if not isinstance(cfg, dict):
        raise ValueError("Invalid Tracecraft profile")
    if cfg.get("backend") == "s3":
        required += ("endpoint", "access_key", "secret_key")
    elif cfg.get("backend") == "hf":
        required += ("hf_token",)
    elif cfg.get("backend") != "local":
        raise ValueError("Expected an explicit Tracecraft backend")
    if not all(isinstance(cfg.get(k), str) and cfg[k].strip() for k in required):
        raise ValueError("Incomplete Tracecraft integration profile")
    if cfg["backend"] == "local":
        from tracecraft.local import Local

        try:
            store = Local(cfg["bucket"], cfg["project"])
        except click.ClickException as exc:
            raise ValueError("Invalid local storage profile") from exc
        # A checkout must not be able to redirect a pinned hook or MCP reader.
        bucket = Path(cfg["bucket"])
        if bucket.resolve() != bucket or store.path.is_relative_to(root):
            raise ValueError("Use a canonical local store outside the project")
    return cfg
