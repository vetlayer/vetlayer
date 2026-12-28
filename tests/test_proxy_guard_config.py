"""The `proxy` command and a config file with a `[guard]` table: a table that is refused starts
nothing, and one that is in the format starts a guarded session."""

import subprocess
import sys

import pytest
from guard_proxy_support import held_token
from proxy_support import WAIT
from test_config import SECRET
from test_config_guard import (
    BIKE_SHOP,
    GUARD_IN_A_COMMENT,
    GUARD_REFUSED,
    GUARD_SENTENCES,
    LINE_SEPARATORS,
    MARK,
    MARKED_REFUSED,
    PLACES_IN_A_NAME,
    SHORT,
    guard,
    marked,
    q,
    sentence,
    under,
)
from test_proxy_config import (
    CLOSED,
    LINE,
    USAGE,
    Ran,
    assert_refused,
    command_for,
    run,
    run_here,
    run_in_process,
)

from vetlayer.proxy.stdio import DIAGNOSTICS

# A line no strict reader reads: relayed without the guard, dropped with it, with one sentence.
NOT_JSON = b"this is not json\n"
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"
HELD = (
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call",'
    b'"params":{"name":"delete_ticket","arguments":{"ticket_id":7}}}\n'
)

IN_THE_FORMAT = [
    "[guard]\n",
    "guard = {}\n",
    guard("tools = []"),
    guard('tools = ["delete_ticket"]'),
    guard("expires_s = 30"),
    guard("max_calls = 1"),
    guard(f'token_param = "{MARK}"'),
    "[guard.proposal]\n",
    "[guard.idempotency]\n",
    marked(),
    BIKE_SHOP,
]


def assert_no_mark(ran: Ran) -> None:
    for mark in (SECRET, MARK, MARK.upper()):
        assert mark.encode() not in ran.err + ran.out


Row = tuple[str, str, int | None]


def some_for_each_key(rows: list[Row], count: int) -> list[Row]:
    """The first `count` rows of each key, the rows that hold a marked value first."""
    chosen: dict[str, list[Row]] = {}
    for row in sorted(rows, key=lambda row: SECRET not in row[0]):
        chosen.setdefault(row[1], []).append(row)
    return [row for found in chosen.values() for row in found[:count]]


# Every refused file goes through `load_config` in test_config_guard.py; the command is given
# these, and one for each sentence as a process of its own, which takes a second.
THROUGH_THE_COMMAND = some_for_each_key(GUARD_REFUSED, 2)
ONE_FOR_EACH_SENTENCE = some_for_each_key(GUARD_REFUSED, 1)
WITHOUT_STDIO = some_for_each_key(GUARD_REFUSED, 1)[::4]


# Refusals first


def test_every_guard_sentence_goes_through_the_command():
    for rows in (THROUGH_THE_COMMAND, ONE_FOR_EACH_SENTENCE):
        assert {key for _, key, _ in rows} | {"tools_many"} == set(GUARD_SENTENCES)


@pytest.mark.parametrize(("text", "key", "position"), THROUGH_THE_COMMAND)
def test_a_guard_table_that_refuses_stops_the_proxy_before_anything_starts(
    tmp_path, proxy_here, text, key, position
):
    ran = run_in_process(proxy_here, tmp_path, text, "--stdio", command_for("echo", SECRET))
    assert_refused(ran, sentence(key, position))
    assert_no_mark(ran)


@pytest.mark.parametrize(("text", "key", "position"), ONE_FOR_EACH_SENTENCE)
def test_one_guard_table_for_each_sentence_stops_a_proxy_started_as_a_command(
    tmp_path, text, key, position
):
    ran = run(tmp_path, text, "--stdio", command_for("echo", SECRET), data=LINE)
    assert_refused(ran, sentence(key, position))
    assert_no_mark(ran)


@pytest.mark.parametrize(("text", "key", "position"), WITHOUT_STDIO)
def test_a_guard_table_that_refuses_stops_the_proxy_without_stdio_too(
    tmp_path, proxy_here, text, key, position
):
    ran = run_in_process(proxy_here, tmp_path, text)
    assert_refused(ran, sentence(key, position))
    assert_no_mark(ran)


@pytest.mark.parametrize("separator", LINE_SEPARATORS)
@pytest.mark.parametrize("shape", GUARD_IN_A_COMMENT)
def test_a_guard_table_after_a_line_break_toml_does_not_know_never_starts_the_proxy(
    tmp_path, proxy_here, shape, separator
):
    text = shape.replace("{0}", separator)
    assert "[guard]" in text.splitlines()  # a line of its own for whatever breaks lines there
    ran = run_in_process(proxy_here, tmp_path, text, "--stdio", command_for("echo"))
    assert_refused(ran, GUARD_SENTENCES["line_separator"])


@pytest.mark.parametrize("separator", LINE_SEPARATORS)
def test_a_line_separator_stops_the_proxy_without_a_guard_table_too(
    tmp_path, proxy_here, separator
):
    text = f"[record]\nmax_file_mb = 8  # the cap{separator}\n"
    ran = run_in_process(proxy_here, tmp_path, text, "--stdio", command_for("echo"))
    assert_refused(ran, GUARD_SENTENCES["line_separator"])


@pytest.mark.parametrize("place", PLACES_IN_A_NAME, ids=["start", "middle", "end"])
@pytest.mark.parametrize("code", [0x3164, 0xFE0F, 0x2800, 0x115F, 0x13441, 0xE0100], ids=hex)
def test_a_name_with_a_filler_a_selector_or_a_blank_stops_the_proxy(
    tmp_path, proxy_here, code, place
):
    name = q(place.replace("{0}", chr(code)))
    for text, expected in (
        (guard(f"tools = [{name}]"), sentence("tools_entry", 0)),
        (under("idempotency", f"delete_ticket = {name}"), sentence("idempotency_name")),
    ):
        ran = run_in_process(proxy_here, tmp_path, text, "--stdio", command_for("echo", MARK))
        assert_refused(ran, expected)
        assert_no_mark(ran)


def test_too_many_tools_stop_the_proxy(tmp_path):
    names = ", ".join(f'"{SECRET}-{n}"' for n in range(1001))
    ran = run(tmp_path, guard(f"tools = [{names}]"), "--stdio", command_for("echo"), data=LINE)
    assert_refused(ran, GUARD_SENTENCES["tools_many"])


@pytest.mark.parametrize(("changes", "key", "position"), MARKED_REFUSED)
def test_no_refusal_of_the_command_repeats_a_value_whatever_position_it_stands_in(
    tmp_path, proxy_here, changes, key, position
):
    command = command_for("echo", MARK)
    ran = run_in_process(proxy_here, tmp_path, marked(**changes), "--stdio", command)
    assert_refused(ran, sentence(SHORT.get(key, key), position))
    assert_no_mark(ran)


# A table in the format: the session is guarded


def assert_guarded(code: int, out: bytes, err: bytes) -> None:
    """Three lines went in, the middle one not JSON: the guard dropped it and said so once."""
    assert code == 0
    assert out == LINE + LINE
    assert err.decode() == DROPPED


@pytest.mark.parametrize("text", IN_THE_FORMAT)
def test_a_file_with_a_guard_table_starts_a_guarded_session(tmp_path, text):
    ran = run(tmp_path, text, "--stdio", command_for("echo", MARK), data=LINE + NOT_JSON + LINE)
    assert ran.started
    assert_guarded(ran.code, ran.out, ran.err)
    assert_no_mark(ran)
    assert (ran.directory / "sessions").is_dir()


@pytest.mark.parametrize("text", IN_THE_FORMAT)
def test_a_file_with_a_guard_table_and_no_stdio_is_refused_with_the_usage_sentence(
    tmp_path, proxy_here, text
):
    ran = run_in_process(proxy_here, tmp_path, text)
    assert_refused(ran, USAGE.rstrip("\n"))
    assert_no_mark(ran)
    assert sorted(path.name for path in ran.directory.iterdir()) == ["config.toml"]


def test_the_bike_shop_file_holds_a_call_of_a_guarded_tool(tmp_path):
    ran = run(tmp_path, BIKE_SHOP, "--stdio", command_for("echo"), data=LINE + HELD + LINE)
    assert ran.code == 0 and ran.err == b""
    lines = ran.out.splitlines(keepends=True)
    assert sorted(lines, key=lambda line: line != LINE)[:2] == [LINE, LINE]
    (answer,) = [line for line in lines if line != LINE]
    held_token(answer, 1)
    assert ran.out.endswith(b"\n") and len(lines) == 3


def test_the_usage_refusal_comes_before_the_guard_table_is_read(tmp_path):
    ran = run(tmp_path, "[guard]\n", "--stdio", "a", "--stdio", "b")
    assert ran.code == 2 and ran.err.decode() == USAGE
    assert not ran.started


@pytest.mark.parametrize("command", [f"TOKEN={SECRET} python", ""])
def test_with_a_guard_table_a_stdio_command_that_is_refused_starts_nothing(tmp_path, command):
    ran = run(tmp_path, marked(), "--stdio", command)
    assert ran.code == 2 and ran.out == b""
    assert ran.err.startswith(b"vetlayer proxy: ") and ran.err.count(b"\n") == 1
    assert not ran.started
    assert_no_mark(ran)
    assert sorted(path.name for path in ran.directory.iterdir()) == ["config.toml"]


def test_with_a_guard_table_the_streams_must_be_open_too(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    (directory / "config.toml").write_text(marked())
    done = subprocess.run(
        f"'{sys.executable}' -m vetlayer proxy --dir '{directory}' --stdio x <&-",
        shell=True,
        capture_output=True,
        timeout=WAIT,
    )
    assert done.returncode == 2
    assert done.stderr.decode() == CLOSED
    assert done.stdout == b""
    assert sorted(path.name for path in directory.iterdir()) == ["config.toml"]


def test_a_guard_table_in_the_default_folder_guards_the_session(tmp_path):
    folder = tmp_path / ".vetlayer"
    folder.mkdir()
    (folder / "config.toml").write_text(BIKE_SHOP)
    done, started = run_here(tmp_path, "--stdio", command_for("echo"), data=LINE + NOT_JSON + LINE)
    assert started
    assert_guarded(done.returncode, done.stdout, done.stderr)


def test_a_guard_table_in_the_default_folder_and_no_stdio_is_refused_and_nothing_is_run(tmp_path):
    folder = tmp_path / ".vetlayer"
    folder.mkdir()
    (folder / "config.toml").write_text(BIKE_SHOP)
    done, started = run_here(tmp_path, data=LINE)
    assert done.returncode == 2
    assert done.stderr.decode() == USAGE
    assert done.stdout == b""
    assert not started
    assert sorted(path.name for path in folder.iterdir()) == ["config.toml"]


def test_a_guarded_session_leaves_the_config_file_as_it_was(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    path = directory / "config.toml"
    path.write_text(BIKE_SHOP)
    path.chmod(0o640)
    before = path.stat()
    ran = run(tmp_path, None, "--stdio", command_for("echo"), data=LINE + NOT_JSON + LINE)
    assert_guarded(ran.code, ran.out, ran.err)
    after = path.stat()
    assert path.read_text() == BIKE_SHOP
    assert (after.st_mode, after.st_mtime_ns, after.st_size) == (
        before.st_mode,
        before.st_mtime_ns,
        before.st_size,
    )


# Without the table the proxy relays


@pytest.mark.parametrize(
    "text",
    [
        '[record]\nkeep = ["*:args.confirm_token", "guard:args.guard"]\n',
        "# [guard]\n[record]\nmax_file_mb = 8\n",
    ],
)
def test_a_file_without_a_guard_table_relays(tmp_path, text):
    ran = run(tmp_path, text, "--stdio", command_for("echo"), data=LINE)
    assert ran.code == 0 and ran.out == LINE and ran.err == b""
    assert ran.started


def test_without_a_guard_table_a_line_that_is_not_json_is_relayed_and_nothing_is_said(tmp_path):
    data = LINE + NOT_JSON + HELD + LINE
    ran = run(tmp_path, "[record]\nmax_file_mb = 8\n", "--stdio", command_for("echo"), data=data)
    assert ran.code == 0 and ran.out == data and ran.err == b""
