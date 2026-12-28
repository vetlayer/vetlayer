"""`vetlayer report`: the full output against goldens, `--since`, freshness and the exit codes.

`expected.txt` and `expected_since.txt` are the stdout of `report(shop)` and of
`report(shop, "--since", "2026-03-05")` under the fixed clock `NOW`; write them again from those two
calls, never by hand, and check that `git diff` shows only the lines that meant to change.
"""

import json
import os
import re
import sqlite3
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest
from report_sessions import hand_index, run, shop_sessions, started
from test_cli import invoke

import vetlayer.cli as cli_module
import vetlayer.index as index_module
import vetlayer.report as report_module
from vetlayer.index import CANNOT_READ, CANNOT_WRITE, UNUSABLE, ReindexError, reindex
from vetlayer.report import _ascii, files_left_out_line

GOLDEN = Path(__file__).parent / "fixtures" / "report"
NOW = datetime(2026, 3, 4, 9, 30, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(cli_module, "_now", lambda: NOW)


@pytest.fixture
def shop(tmp_path):
    shop_sessions(tmp_path)
    return tmp_path


def report(directory, *args):
    return invoke("report", "--dir", str(directory), *args)


def normalized(stdout, folder):
    """The JSON with the folder and the recorder's random session ids replaced by placeholders."""
    stdout = stdout.replace(json.dumps(str((folder / "sessions").resolve())), '"<directory>"')
    for number, row in enumerate(json.loads(stdout)["pairing"]["stopped"], 1):
        stdout = stdout.replace(json.dumps(row["session"]), f'"<session {number}>"')
    return stdout


def test_the_text_report_matches_its_golden_byte_for_byte(shop):
    result = report(shop)
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (GOLDEN / "expected.txt").read_text()


def test_the_json_report_matches_its_golden_byte_for_byte(shop):
    result = report(shop, "--json")
    assert result.exit_code == 0 and result.stderr == ""
    assert normalized(result.stdout, shop) == (GOLDEN / "expected.json").read_text()


def test_the_windowed_text_report_matches_its_golden(shop):
    result = report(shop, "--since", "2026-03-05")
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (GOLDEN / "expected_since.txt").read_text()


def test_the_json_has_the_pinned_keys_in_order(shop):
    data = json.loads(report(shop, "--json").stdout)
    assert list(data) == [
        "schema",
        "since",
        "directory",
        "totals",
        "tools",
        "pairs",
        "triples",
        "sequence_limit_reached",
        "sessions_ending_in_error",
        "writes_without_prior_read",
        "never_called",
        "repeated_calls",
        "pairing",
        "guard",
    ]
    assert data["schema"] == 1 and data["since"] is None
    assert list(data["totals"]) == [
        "sessions",
        "tool_calls",
        "errors",
        "no_response",
        "calls_answered_by_guard",
        "pairing_stopped",
        "unpaired",
        "first_session_start",
        "last_session_start",
    ]


def numbers(value, found=None):
    """Every number of a JSON value as the text prints it; the schema number is left out."""
    found = [] if found is None else found
    if isinstance(value, dict):
        for key, item in value.items():
            if key != "schema":
                numbers(item, found)
    elif isinstance(value, list):
        for item in value:
            numbers(item, found)
    elif isinstance(value, float):
        found.append(f"{value:.1f}%")
    elif isinstance(value, int) and not isinstance(value, bool):
        found.append(str(value))
    return found


def test_every_number_in_the_text_is_in_the_json_and_the_other_way_round(shop):
    text = report(shop).stdout
    data = json.loads(report(shop, "--json").stdout)
    del data["pairing"]["stopped"]  # the session ids are in the JSON only
    # Without a guarded session the text has one sentence for the guard and no line in the totals.
    assert data.pop("guard")["sessions"] == 0
    assert data["totals"].pop("calls_answered_by_guard") == 0
    text = re.sub(r"^[0-9]\. ", "", text, flags=re.M)
    text = re.sub(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+Z", "", text)
    printed = Counter(re.findall(r"[0-9]+(?:\.[0-9]%|)", text))
    expected = Counter(numbers(data)) + Counter([str(len(data["never_called"]["tools"]))])
    assert printed == expected


def test_two_runs_print_identical_bytes(shop):
    assert report(shop).stdout == report(shop).stdout
    assert report(shop, "--json").stdout == report(shop, "--json").stdout


def test_the_text_is_ascii_without_control_bytes_and_within_100_columns(shop):
    text = report(shop).stdout
    assert text.isascii() and "\x1b" not in text and "\r" not in text and "\t" not in text
    assert max(len(line) for line in text.splitlines()) <= 100
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_the_json_ends_with_a_newline_and_is_ascii(shop):
    out = report(shop, "--json").stdout
    assert out.endswith("}\n") and out.isascii()


def test_an_index_with_no_sessions_says_so(tmp_path):
    (tmp_path / "sessions").mkdir()
    folder = (tmp_path / "sessions").resolve()
    assert report(tmp_path).stdout == f"No recorded sessions in {folder}.\n"
    data = json.loads(report(tmp_path, "--json").stdout)
    assert data["directory"] == str(folder)
    assert data["totals"]["sessions"] == 0
    assert data["tools"] == data["pairs"] == data["triples"] == []
    assert data["writes_without_prior_read"] == data["repeated_calls"] == []
    assert data["never_called"] == {"listed": 0, "tools": []}
    assert data["sessions_ending_in_error"]["tools"] == []


def test_a_window_with_no_sessions_says_so(shop):
    result = report(shop, "--since", "2030-01-01")
    folder = (shop / "sessions").resolve()
    assert result.exit_code == 0
    assert result.stdout == (
        f"No recorded session in {folder} has a last recorded event at or after "
        "2030-01-01T00:00:00.000Z.\n"
    )
    data = json.loads(report(shop, "--since", "2030-01-01", "--json").stdout)
    assert data["since"] == "2030-01-01T00:00:00.000Z" and data["totals"]["sessions"] == 0


def test_the_stderr_line_counts_rows_left_out(tmp_path):
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    run(session, "get_customers", {})
    session.close("close")
    report(tmp_path)
    connection = sqlite3.connect(tmp_path / "index.db")
    connection.execute("INSERT INTO calls (session, seq, tool) VALUES ('ghost', 1, 'x')")
    connection.commit()
    connection.close()
    result = report(tmp_path)
    assert (
        result.stderr == "vetlayer: Rows of the index left out because a value cannot be used: 1.\n"
    )


def test_a_section_with_nothing_prints_its_fixed_sentence(tmp_path):
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    run(session, "get_customers", {})
    session.close("close")
    text = report(tmp_path).stdout
    assert " > " not in text
    for sentence in (
        "No session has two tool calls.",
        "No session has three tool calls.",
        "0 of 1 sessions with a recorded tool call.",
        "No session has a last recorded tool call that returned an error.",
        "No call to a tool VetLayer classes as a write came without an earlier call to a tool "
        "it classes as a read.",
        "No call was repeated with the same tool and the same arguments in a session.",
    ):
        assert sentence in " ".join(text.split())
    assert "Listed and never called: 8" in text


def test_a_list_with_every_tool_called_says_none_was_left(tmp_path):
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC), listed=False)
    session.list_tools([])
    run(session, "x")
    session.close("close")
    text = " ".join(report(tmp_path).stdout.split())
    assert "Tools listed: 0 No tool was listed and never called." in text


def test_since_takes_a_day_a_moment_and_a_span(shop):
    def sessions(*args):
        return json.loads(report(shop, "--json", *args).stdout)["totals"]["sessions"]

    assert sessions("--since", "2026-03-03") == 8
    assert sessions("--since", "2026-03-03T09:30:00Z") == 8
    assert sessions("--since", "2026-03-03T09:30:01Z") == 7
    assert sessions("--since", "2d") == 9
    assert sessions("--since", "24h") == 8
    assert sessions("--since", "1h") == 7


def test_the_window_start_is_printed_when_there_is_one(shop):
    text = report(shop, "--since", "2026-03-05").stdout
    assert (
        "Window: sessions whose last recorded event is at or after 2026-03-05T00:00:00.000Z; "
        "each is counted whole."
    ) in text
    assert "Window:" not in report(shop).stdout
    assert json.loads(report(shop, "--since", "2026-03-05", "--json").stdout)["since"] == (
        "2026-03-05T00:00:00.000Z"
    )


@pytest.mark.parametrize(
    "value", ["", "7x", "2026-13-40", "-3d", "0d", "x" * 300, "plantedmark9921"]
)
def test_a_bad_since_is_refused_without_echo(shop, value):
    result = report(shop, "--since", value)
    assert result.exit_code == 2 and result.stdout == ""
    assert "--since must be" in result.stderr
    assert "plantedmark" not in result.stderr and "xxxx" not in result.stderr
    assert "Traceback" not in result.stderr


# Freshness


def age(directory, seconds=10):
    """Make the index and every session file older than the next thing written."""
    past = time.time_ns() - seconds * 10**9
    for path in [directory / "sessions", *(directory / "sessions").glob("*.jsonl")]:
        os.utime(path, ns=(past - 10**9, past - 10**9))
    os.utime(directory / "index.db", ns=(past, past))


def test_a_missing_index_is_built(shop):
    assert not (shop / "index.db").exists()
    assert report(shop).exit_code == 0
    assert (shop / "index.db").is_file()


def test_an_index_older_than_a_new_session_file_is_rebuilt(shop):
    report(shop)
    age(shop)
    session = started(shop, datetime(2026, 3, 7, tzinfo=UTC))
    run(session, "get_customers", {})
    session.close("close")
    data = json.loads(report(shop, "--json").stdout)
    assert data["totals"]["sessions"] == 11


def test_an_index_older_than_an_edited_session_file_is_rebuilt(shop):
    report(shop)
    age(shop)
    victim = next((shop / "sessions").glob("*.jsonl"))
    os.utime(victim, None)
    before = os.stat(shop / "index.db").st_mtime_ns
    report(shop)
    assert os.stat(shop / "index.db").st_mtime_ns > before


def test_an_untouched_index_is_not_rebuilt(shop):
    report(shop)
    age(shop)
    before = os.stat(shop / "index.db")
    first = report(shop).stdout
    after = os.stat(shop / "index.db")
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert first == (GOLDEN / "expected.txt").read_text()


def test_an_index_of_the_previous_version_is_rebuilt_when_sessions_exist(shop):
    hand_index(shop / "index.db", version=1)
    assert report(shop).stdout == (GOLDEN / "expected.txt").read_text()


def test_an_index_of_another_version_is_rebuilt_when_sessions_exist(shop):
    hand_index(shop / "index.db", version=99)
    assert report(shop).stdout == (GOLDEN / "expected.txt").read_text()


def test_an_index_that_is_not_sqlite_is_rebuilt_when_sessions_exist(shop):
    (shop / "index.db").write_bytes(b"not a database" * 100)
    age(shop, seconds=-10)
    assert report(shop).stdout == (GOLDEN / "expected.txt").read_text()


def test_an_index_of_another_version_without_sessions_is_refused(tmp_path):
    hand_index(tmp_path / "index.db", version=99)
    result = report(tmp_path)
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {UNUSABLE}\n"


def test_a_missing_directory_is_refused(tmp_path):
    result = report(tmp_path / "plantedmark5531")
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {CANNOT_READ}\n"


def test_a_directory_that_is_a_file_is_refused(tmp_path):
    (tmp_path / "plantedmark5532").write_text("x")
    result = report(tmp_path / "plantedmark5532", "--json")
    assert result.exit_code == 2 and result.stdout == ""
    assert "plantedmark" not in result.stderr


def test_a_rebuild_that_fails_is_one_sentence(shop, monkeypatch):
    def refuse(directory):
        raise ReindexError(CANNOT_WRITE)

    monkeypatch.setattr(report_module, "reindex", refuse)
    result = report(shop, "--json")
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {CANNOT_WRITE}\n"


def test_an_index_locked_by_another_connection_is_one_sentence(shop, monkeypatch):
    reindex(shop)
    age(shop)
    monkeypatch.setattr(report_module, "BUSY_WAIT_SECONDS", 0.05)
    other = sqlite3.connect(shop / "index.db", isolation_level=None)
    try:
        other.execute("BEGIN EXCLUSIVE")
        result = report(shop, "--json")
    finally:
        other.close()
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {report_module.LOCKED}\n"


def test_report_is_hidden_and_has_help():
    assert "report" not in invoke("--help").stdout
    helped = invoke("report", "--help")
    assert helped.exit_code == 0
    for option in ("--dir", "--since", "--json"):
        assert option in helped.stdout


def test_the_default_directory_is_dot_vetlayer(tmp_path, monkeypatch):
    shop_sessions(tmp_path / ".vetlayer")
    monkeypatch.chdir(tmp_path)
    assert invoke("report").stdout == (GOLDEN / "expected.txt").read_text()


def test_the_directory_path_is_never_echoed(tmp_path):
    weird = tmp_path / "plantedmark7714"
    weird.mkdir()
    shop_sessions(weird)
    result = report(weird)
    assert "plantedmark" not in result.stdout + result.stderr


def test_the_folder_of_the_empty_sentence_is_printable_ascii_in_text_and_real_in_json(tmp_path):
    odd = tmp_path / "a\nb\x1b[31mc"
    (odd / "sessions").mkdir(parents=True)
    out = report(odd).stdout
    assert out.count("\n") == 1 and "\x1b" not in out
    assert out == f"No recorded sessions in {_ascii(str((odd / 'sessions').resolve()))}.\n"
    assert json.loads(report(odd, "--json").stdout)["directory"] == str(
        (odd / "sessions").resolve()
    )


def test_a_session_open_for_days_is_in_a_short_window_with_all_its_calls(tmp_path):
    session = started(tmp_path, datetime(2026, 2, 20, tzinfo=UTC))
    run(session, "get_customers", {})
    session.clock.now = datetime(2026, 3, 4, 8, 0, tzinfo=UTC)
    run(session, "list_tickets", {})
    session.close("close")
    data = json.loads(report(tmp_path, "--since", "1d", "--json").stdout)
    assert data["totals"]["sessions"] == 1 and data["totals"]["tool_calls"] == 2
    assert data["pairs"] == [{"tools": ["get_customers", "list_tickets"], "count": 1}]


def test_a_folder_without_sessions_gives_the_empty_report_and_no_index(tmp_path):
    result = report(tmp_path)
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == f"No recorded sessions in {(tmp_path / 'sessions').resolve()}.\n"
    assert list(tmp_path.iterdir()) == []
    data = json.loads(report(tmp_path, "--json").stdout)
    assert data["totals"]["sessions"] == 0 and list(tmp_path.iterdir()) == []


def test_a_sessions_entry_that_is_a_file_gives_the_empty_report_and_no_index(tmp_path):
    (tmp_path / "sessions").write_text("x")
    assert report(tmp_path).exit_code == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["sessions"]


def test_since_in_the_first_millennium_is_padded_to_four_digits(shop):
    data = json.loads(report(shop, "--since", "0999-01-01", "--json").stdout)
    assert data["since"] == "0999-01-01T00:00:00.000Z"


def test_an_index_as_old_as_a_session_file_is_rebuilt(shop):
    report(shop)
    moment = time.time_ns() - 10 * 10**9
    for path in [shop / "sessions", *(shop / "sessions").glob("*.jsonl"), shop / "index.db"]:
        os.utime(path, ns=(moment, moment))
    report(shop)
    assert (shop / "index.db").stat().st_mtime_ns > moment


def test_a_deleted_session_file_makes_the_index_stale_through_the_directory(shop):
    report(shop)
    age(shop)
    next((shop / "sessions").glob("*.jsonl")).unlink()
    data = json.loads(report(shop, "--json").stdout)
    assert data["totals"]["sessions"] == 9


def test_the_index_is_opened_read_only(shop, monkeypatch):
    seen = []

    def write_through(source, folder):
        try:
            source.connection.execute("CREATE TABLE planted (a)")
        except sqlite3.OperationalError as exc:
            seen.append(str(exc))
        return real(source, folder)

    real = report_module.build_data
    monkeypatch.setattr(report_module, "build_data", write_through)
    assert report(shop).exit_code == 0
    assert seen == ["attempt to write a readonly database"]


def test_a_session_file_dated_in_the_future_gives_a_correct_report_each_time(shop):
    future = time.time_ns() + 86_400 * 10**9
    victim = next((shop / "sessions").glob("*.jsonl"))
    os.utime(victim, ns=(future, future))
    golden = (GOLDEN / "expected.txt").read_text()
    seen = []
    for _ in range(2):
        assert report(shop).stdout == golden
        seen.append((shop / "index.db").stat().st_mtime_ns)
    assert seen[0] != seen[1]


def test_totals_say_in_how_many_sessions_pairing_stopped_before_the_unpaired_count(shop):
    text = report(shop).stdout
    assert "  Sessions in which pairing stopped: 3\n  Responses recorded as unpaired: 4\n" in text
    data = json.loads(report(shop, "--json").stdout)
    assert data["totals"]["pairing_stopped"] == data["pairing"]["sessions_stopped"] == 3


def pairing_section(text):
    return " ".join(text[text.index("8. Pairing") :].split())


def test_a_stop_by_the_limit_is_described_truthfully(tmp_path, monkeypatch):
    monkeypatch.setattr("vetlayer.record.MAX_PENDING", 2)
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    for number in range(3):
        session.client({"jsonrpc": "2.0", "id": 100 + number, "method": "ping"})
    run(session, "get_customers", {})
    session.close("close")
    text = report(tmp_path).stdout
    assert "client  limit" in text and "client  limit         1" in text
    section = pairing_section(text)
    assert "while every line of the requesting side was plain" not in section
    assert (
        "The recorder pairs a response with its request until, on the requesting side, a line is "
        "not plain, a line is reported lost, or more requests are outstanding than it tracks."
    ) in section
    assert "more requests were outstanding than the recorder tracks" in section


def test_a_response_after_a_stop_is_unpaired_and_its_call_has_no_recorded_response(tmp_path):
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    early = session.call("get_customers", {})
    session.client({"jsonrpc": "2.0", "id": 90, "method": "ping", "extra": 1})
    session.result(early, {"content": []})
    session.close("close")
    text = report(tmp_path).stdout
    assert "  Calls with no recorded response: 1\n" in text
    assert "  Responses recorded as unpaired: 1\n" in text
    section = pairing_section(text)
    assert (
        "Side is the side whose requests are no longer paired. From the line that stopped it, no "
        "response to that side's requests is paired, including responses to its earlier "
        "requests."
    ) in section


def test_the_single_response_clause_covers_all_three_ways_a_response_goes_unpaired(shop):
    section = pairing_section(report(shop).stdout)
    assert (
        "A response it did not pair is recorded as unpaired. While pairing runs, a single response "
        "is unpaired too when it matches no single outstanding request, or when its result has a "
        "key that looks like one the recorder reads or has keys too long to be compared."
    ) in section


def test_the_meanings_of_id_and_lookalike_say_what_the_recorder_refuses(tmp_path):
    write_pairing = {"a": ("id", "lookalike", 1, 0), "b": ("other", None, 1, 0)}
    path = hand_index(
        tmp_path / "index.db",
        sessions=[("a", "2026-03-01T00:00:00.000Z"), ("b", "2026-03-02T00:00:00.000Z")],
        pairing=write_pairing,
    )
    assert path.exists()
    text = " ".join(report(tmp_path).stdout.split())
    assert (
        "id: a request had an id that is not an integer from 0 to 2147483647 or a string of 1 to "
        "128 printable ASCII characters with no space at either end"
    ) in text
    assert (
        "lookalike: a client tools/call or initialize request had a key in params or clientInfo "
        "that looks like one the recorder reads, without being exactly it, or had keys too long "
        "to be compared"
    ) in text
    assert (
        "other: a cause this version does not know, or a record of pairing in the session end "
        "that could not be read"
    ) in text


def test_the_help_of_report_describes_the_pairing_section():
    helped = " ".join(invoke("report", "--help").stdout.split())
    assert "the pairing of responses with requests" in helped
    assert "seven" not in helped


def test_session_ids_are_in_the_json_and_never_in_the_text(shop):
    data = json.loads(report(shop, "--json").stdout)
    found = [row["session"] for row in data["pairing"]["stopped"]]
    assert len(found) == 3 and found == sorted(found)
    text = report(shop).stdout
    for session in found:
        assert session in report(shop, "--json").stdout
        assert session not in text
    assert "s_0" not in text


def test_the_stopped_list_follows_since(shop):
    everything = json.loads(report(shop, "--json").stdout)["pairing"]["stopped"]
    windowed = json.loads(report(shop, "--json", "--since", "2026-03-08").stdout)
    assert len(everything) == 3 and len(windowed["pairing"]["stopped"]) == 2


# --- more session files than the index reads ----------------------------------------


def over_cap_folder(directory, files, cap, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_FILES", cap)
    monkeypatch.setattr(report_module, "MAX_FILES", cap)
    sessions = directory / "sessions"
    sessions.mkdir()
    for number in range(files):
        (sessions / f"s_{number:02d}.jsonl").write_bytes(b"")
    (sessions / "notes.txt").write_bytes(b"")
    (sessions / ".jsonl").write_bytes(b"")


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_a_folder_with_more_session_files_than_are_read_says_so_once(tmp_path, monkeypatch, flags):
    over_cap_folder(tmp_path, 5, 2, monkeypatch)
    # The two files the index reads are empty, so they cannot be read as a recording: said too.
    expected = (
        "vetlayer: too many session files; the rest were skipped (5 in the folder, 2 read)\n"
        f"{files_left_out_line(2, 2)}\n"
    )
    built = report(tmp_path, *flags)
    assert built.exit_code == 0
    assert built.stderr == expected
    fresh = report(tmp_path, *flags)
    assert fresh.stderr == expected
    assert fresh.stdout == built.stdout
    if flags:
        assert json.loads(fresh.stdout)["totals"]["sessions"] == 0


def test_a_folder_at_exactly_the_cap_prints_nothing(tmp_path, monkeypatch):
    over_cap_folder(tmp_path, 2, 2, monkeypatch)
    assert report(tmp_path).stderr == f"{files_left_out_line(2, 2)}\n"
    assert report(tmp_path, "--json").stderr == f"{files_left_out_line(2, 2)}\n"


def test_a_folder_one_over_the_cap_says_so(tmp_path, monkeypatch):
    over_cap_folder(tmp_path, 3, 2, monkeypatch)
    assert "(3 in the folder, 2 read)\n" in report(tmp_path).stderr
