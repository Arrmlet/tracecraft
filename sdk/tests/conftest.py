"""Keep SDK tests independent of developer profiles, sessions and live storage."""

import socket

import pytest


@pytest.fixture(autouse=True)
def isolated_client(monkeypatch, tmp_path_factory):
    # A checkout-local .tracecraft.json takes precedence over the home profile.
    # Isolate both locations even if a test only overrides one of them.
    root = tmp_path_factory.mktemp("client")
    home, work = root / "home", root / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for name in (
        "TRACECRAFT_CONFIG",
        "TRACECRAFT_AGENT",
        "CLAUDE_CONFIG_DIR",
        "CODEX_HOME",
        "HERMES_HOME",
        "OPENCLAW_STATE_DIR",
        "OPENCLAW_HOME",
        "OPENCLAW_PROFILE",
        "T3CODE_HOME",
        "HF_HOME",
        "HF_TOKEN",
        "HF_TOKEN_PATH",
        "HF_ENDPOINT",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_PROFILE",
        "AWS_DEFAULT_PROFILE",
        "AWS_CONFIG_FILE",
        "AWS_SHARED_CREDENTIALS_FILE",
        "AWS_ENDPOINT_URL",
        "AWS_ENDPOINT_URL_S3",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")

    # Moto intercepts calls before socket I/O. Real storage tests live in
    # benchmarks/recovery_smoke.py and run separately against disposable MinIO.
    def offline(*args, **kwargs):
        pytest.fail("SDK tests must use a mock storage backend. Network attempt blocked.")

    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket.socket, "connect_ex", offline)
