"""The allowlist grammar, the salt file, and the fixed sets the recorder checks names against."""

import os
import stat
import sys

import pytest

from vetlayer.record import (
    KNOWN_CAPABILITIES,
    KNOWN_METHODS,
    Allowlist,
    load_salt,
)

POSIX = sys.platform != "win32"


def test_parse_reads_tool_and_path():
    allowlist = Allowlist.parse(["*:args.status", "search_tickets:args.limit", "*:error.message"])
    assert allowlist.entries == frozenset(
        {
            ("*", ("args", "status")),
            ("search_tickets", ("args", "limit")),
            ("*", ("error", "message")),
        }
    )


def test_empty_allowlist_has_no_entries():
    assert Allowlist.empty().entries == frozenset()
    assert Allowlist.parse([]).entries == frozenset()


def test_parse_splits_on_the_last_colon():
    allowlist = Allowlist.parse(["acme.v2:list:args.page.size", "a:b:result.x"])
    assert allowlist.entries == frozenset(
        {("acme.v2:list", ("args", "page", "size")), ("a:b", ("result", "x"))}
    )


def test_parse_keeps_dots_in_the_tool_name():
    allowlist = Allowlist.parse(["bike.shop.find:args.q"])
    assert allowlist.entries == frozenset({("bike.shop.find", ("args", "q"))})


def test_parse_accepts_a_generator_and_duplicates():
    allowlist = Allowlist.parse(e for e in ["*:args.a", "*:args.a"])
    assert allowlist.entries == frozenset({("*", ("args", "a"))})


BAD = [
    "args.status",  # no colon
    "*:status",  # path does not start with args./result.
    "*:args",  # nothing after args
    "*:args.",  # empty key
    "*:args..x",  # empty key
    "*:result",  # nothing after result
    "*:error",  # error needs .message
    "*:error.code",
    "*:error.message.x",
    "*:Args.x",  # case matters
    ":args.x",  # empty tool
    "",
    "*:",
    5,
    None,
    b"*:args.x",
]


@pytest.mark.parametrize("bad", BAD)
def test_parse_rejects_with_the_position_only(bad):
    with pytest.raises(ValueError) as caught:
        Allowlist.parse(["*:args.ok", bad])
    message = str(caught.value)
    assert "1" in message
    if isinstance(bad, str) and bad:
        assert bad not in message


def test_the_rejection_never_echoes_a_secret():
    secret = "sk-live-" + "0123456789abcdef"
    with pytest.raises(ValueError) as caught:
        Allowlist.parse([f"delete_ticket:{secret}"])
    assert secret not in str(caught.value)
    assert "delete_ticket" not in str(caught.value)


def test_allowlist_is_immutable():
    allowlist = Allowlist.parse(["*:args.a"])
    with pytest.raises(AttributeError):
        allowlist.entries = frozenset()  # type: ignore[misc]


def test_known_methods_come_from_the_sdk():
    for name in [
        "tools/call",
        "tools/list",
        "initialize",
        "ping",
        "notifications/initialized",
        "notifications/cancelled",
        "sampling/createMessage",
    ]:
        assert name in KNOWN_METHODS
    assert "other" not in KNOWN_METHODS
    assert all(isinstance(m, str) for m in KNOWN_METHODS)


def test_known_capabilities_cover_both_sides():
    for name in ["sampling", "roots", "elicitation", "experimental", "tools", "prompts", "logging"]:
        assert name in KNOWN_CAPABILITIES


def test_load_salt_creates_then_rereads(tmp_path):
    first = load_salt(tmp_path / "vl")
    assert isinstance(first, bytes) and len(first) == 32
    assert load_salt(tmp_path / "vl") == first
    assert load_salt(tmp_path / "other") != first


@pytest.mark.skipif(not POSIX, reason="POSIX modes")
def test_salt_file_and_directory_modes(tmp_path):
    load_salt(tmp_path / "vl")
    assert stat.S_IMODE(os.stat(tmp_path / "vl" / "salt").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "vl").st_mode) == 0o700


def test_load_salt_refuses_a_short_salt_file(tmp_path):
    (tmp_path / "salt").write_bytes(b"short")
    with pytest.raises(ValueError):
        load_salt(tmp_path)
