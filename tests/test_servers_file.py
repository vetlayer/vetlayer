"""The committed `servers.yaml`: it loads, holds no credential and states the real limits."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from mcp.client import streamable_http

from vetlayer import scan, surface

ROOT = Path(__file__).resolve().parent.parent
SERVERS = ROOT / "servers.yaml"
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def comment_text() -> str:
    lines = SERVERS.read_text(encoding="utf-8").splitlines()
    return "\n".join(line.lstrip("# ").rstrip() for line in lines if line.startswith("#"))


def test_it_loads_through_the_scan_loader():
    entries = scan.load_servers(SERVERS)
    assert len(entries) >= 1


def test_it_has_an_entry_without_header_env_and_every_header_env_is_a_variable_name():
    entries = scan.load_servers(SERVERS)
    assert any(entry.header_env is None for entry in entries)
    for entry in entries:
        if entry.header_env is not None:
            assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entry.header_env)


def test_no_url_has_userinfo_a_query_or_a_fragment():
    for entry in scan.load_servers(SERVERS):
        parts = urlsplit(entry.url)
        assert parts.scheme == "https"
        assert "@" not in parts.netloc
        assert parts.username is None and parts.password is None
        assert parts.query == "" and parts.fragment == ""


def test_the_comment_states_the_limits_the_module_enforces():
    text = " ".join(comment_text().split())
    assert f"{NUMBER_WORDS[scan.CONCURRENCY]} servers at a time" in text
    assert f"gives each attempt {scan.TIMEOUT_S:g} seconds" in text
    grace = streamable_http._TERMINATION_GRACE_SECONDS
    assert f"closing the session can add up to {grace:g} more" in text
    assert f"at most {surface.MAX_TOOLS} tools" in text
    assert f"{surface.MAX_READ_BYTES // 2**20} MiB in all" in text
    assert scan.MAX_RETRIES == 1
    assert (
        f"a server that cannot be connected to is tried once more after a "
        f"{scan.RETRY_PAUSE_S:g} second pause"
    ) in text
    assert "a server that does not answer in time is not tried again" in text
    assert "vetlayer-scan/<version>" in text


def test_the_comment_describes_the_file_and_the_command():
    text = comment_text()
    assert "vetlayer scan --servers servers.yaml --out scan-out" in text
    for key in ("name", "url", "header_env"):
        assert f"`{key}`" in text
    assert "Authorization: Bearer <value>" in text
    assert "auth_required" in text
    assert (
        "A scan opens an MCP session with each server, reads its tool list and closes the "
        "session, the same requests `vetlayer lint --url` makes. It calls no tool."
    ) in " ".join(text.split())


def test_the_comment_says_the_format_has_no_place_for_a_key():
    text = " ".join(comment_text().split())
    assert "the format has no place for one: a URL with userinfo or a query is refused" in text


def test_the_comment_gives_the_registry_steps():
    text = comment_text()
    assert "scripts/registry_to_servers.py registry-*.json > registry-servers.yaml" in text
    assert "metadata.nextCursor" in text
    assert "Keep the export and the generated file out of the repository." in text


def test_the_ignore_file_covers_scan_output_and_registry_files():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    for pattern in ("scan-out/", "registry-*.json", "registry-servers.yaml"):
        assert pattern in lines
