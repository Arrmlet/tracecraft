"""Storage backend factory shared by initialization, the CLI and integrations."""

from tracecraft.config import load_config


def get_store():
    """Load config and return the right storage backend."""
    cfg = load_config()
    return store_from_config(cfg), cfg


def store_from_config(cfg, *, private=True):
    """Construct the backend without resolving a different project or agent."""
    backend = cfg.get("backend", "s3")

    if backend == "local":
        from tracecraft.local import Local

        return Local(bucket=cfg["bucket"], project=cfg["project"])
    if backend == "hf":
        from tracecraft.hf import HF

        return HF(
            bucket=cfg["bucket"],
            project=cfg["project"],
            token=cfg.get("hf_token"),
            private=private,
        )
    else:
        from tracecraft.s3 import S3

        return S3(
            endpoint=cfg["endpoint"],
            bucket=cfg["bucket"],
            project=cfg["project"],
            access_key=cfg["access_key"],
            secret_key=cfg["secret_key"],
        )
