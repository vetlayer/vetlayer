"""The index is a cache on disk that anyone can edit: the report treats it as untrusted."""

import json
import os
import sqlite3

import pytest
from test_cli import invoke

from vetlayer.index import CANNOT_READ, SCHEMA_VERSION, UNUSABLE

ESCAPE = "red\x1b[31m\x1b]0;title\x07tool"
NEWLINE = "first\nsecond\r\nthird\ttab\x7f"
LONG = "n" * 5000
LOOSE = (
    "CREATE TABLE sessions (id, started, ended, client, client_version, protocol, tool_calls,"
    " errors, end_reason, last_event, pairing_stopped_client, pairing_stopped_server, responses,"
    " unpaired, guard, tool_lists, guard_unwritten, guard_unsaid, guard_passed_on,"
    " held_outside_calls, confirmed_outside_calls, guard_whole)",
    "CREATE TABLE calls (session, seq, tool, ok, ms, bytes, error_code, is_write, guarded,"
    " confirmed, guard, guard_cause, args_hash, t)",
    "CREATE TABLE tools_seen (name, first_seen, last_seen, calls, errors, listed, is_write)",
    "CREATE TABLE session_tools (session, name)",
    "CREATE TABLE guard_other (session, cause, n)",
    "CREATE TABLE guarded_tools (session, name, listed)",
    "CREATE TABLE built_from (files, digest)",
)


def write(path, sessions=(), calls=(), tools=(), listings=(), pairing=(), version=SCHEMA_VERSION):
    """A database with no constraints, so that it can hold what a hand edit would put there."""
    connection = sqlite3.connect(path)
    for statement in LOOSE:
        connection.execute(statement)
    for sid, begun in sessions:
        connection.execute(
            "INSERT INTO sessions"
            " (id, started, last_event, tool_calls, errors, responses, unpaired)"
            " VALUES (?, ?, ?, 0, 0, 0, 0)",
            (sid, begun, begun),
        )
    for sid, seq, name, ok, is_write, args in calls:
        connection.execute(
            "INSERT INTO calls (session, seq, tool, ok, is_write, args_hash)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (sid, seq, name, ok, is_write, args),
        )
    for name, listed in tools:
        connection.execute(
            "INSERT INTO tools_seen (name, last_seen, calls, errors, listed)"
            " VALUES (?, ?, 0, 0, ?)",
            (name, "2026-03-01T00:00:00.000Z", listed),
        )
    for sid, client, server, responses, unpaired in pairing:
        connection.execute(
            "UPDATE sessions SET pairing_stopped_client = ?, pairing_stopped_server = ?,"
            " responses = ?, unpaired = ? WHERE id IS ?",
            (client, server, responses, unpaired, sid),
        )
    for sid, name in listings:
        connection.execute("INSERT INTO session_tools VALUES (?, ?)", (sid, name))
    connection.execute(f"PRAGMA user_version = {version}")
    connection.commit()
    connection.close()


def hostile(tmp_path):
    names = [ESCAPE, NEWLINE, LONG, "caf\u00e9"]
    calls = []
    for n, name in enumerate(names + names + [names[0]], 1):
        calls.append(("s1", n, name, 0 if n % 2 else 1, n % 2, "h" if n > 4 else None))
    write(
        tmp_path / "index.db",
        sessions=[("s1", "2026-03-01T00:00:00.000Z"), ("s2", LONG)],
        calls=calls,
        listings=[("s1", name) for name in names],
    )


def test_names_with_escapes_newlines_and_thousands_of_characters_never_reach_stdout_raw(tmp_path):
    hostile(tmp_path)
    result = invoke("report", "--dir", str(tmp_path))
    assert result.exit_code == 0 and result.stderr == ""
    out = result.stdout
    assert all(" " <= ch <= "~" or ch == "\n" for ch in out)
    assert "red?[31m?]0;title?tool" in out
    assert "first?second??third?tab?" in out
    assert "n" * 61 not in out and "n" * 57 + "..." in out
    assert max(len(line) for line in out.splitlines()) <= 100
    assert "Traceback" not in out


def test_the_json_keeps_the_names_as_stored_and_holds_no_raw_control_byte(tmp_path):
    hostile(tmp_path)
    result = invoke("report", "--dir", str(tmp_path), "--json")
    assert result.exit_code == 0
    out = result.stdout
    assert out.isascii() and all(ch >= " " and ch != "\x7f" for ch in out.replace("\n", ""))
    names = {row["tool"] for row in json.loads(out)["tools"]}
    assert {ESCAPE, NEWLINE, LONG} <= names


def test_rows_with_values_of_the_wrong_type_are_skipped_and_counted(tmp_path):
    good = [("s1", 1, "list_tickets", 1, 0, None), ("s1", 2, "put_ticket_by_id", 1, 1, None)]
    bad = [
        ("s1", "two", "list_tickets", 1, 0, None),
        ("s1", 3, None, 1, 0, None),
        ("s1", -4, "list_tickets", 1, 0, None),
        ("s1", 5, "list_tickets", 7, 0, None),
        ("s1", 6, "list_tickets", 1, "yes", None),
        ("s1", 7, "list_tickets", 1, 0, 12345),
        (None, 8, "list_tickets", 1, 0, None),
        ("s1", 9, 5, 1, 0, None),
        ("s1", 10, b"blob", 1, 0, None),
    ]
    write(
        tmp_path / "index.db",
        sessions=[("s1", "2026-03-01T00:00:00.000Z")],
        calls=good + bad,
        tools=[(None, 1), ("put_ticket_by_id", 1)],
        listings=[("s1", None), ("s1", "put_ticket_by_id"), ("s1", 7), ("ghost", "x")],
    )
    result = invoke("report", "--dir", str(tmp_path), "--json")
    assert result.exit_code == 0
    assert result.stderr == (
        "vetlayer: Rows of the index left out because a value cannot be used: 12.\n"
    )
    data = json.loads(result.stdout)
    assert data["totals"]["tool_calls"] == 2
    assert data["never_called"] == {"listed": 1, "tools": []}


def test_a_start_that_is_not_text_is_left_out_of_the_span(tmp_path):
    write(tmp_path / "index.db", sessions=[("s1", 12345), ("s2", "2026-03-01T00:00:00.000Z")])
    totals = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)["totals"]
    assert totals["first_session_start"] == "2026-03-01T00:00:00.000Z"


def test_a_name_that_is_not_utf8_is_read_with_a_replacement(tmp_path):
    write(tmp_path / "index.db", sessions=[("s1", "2026-03-01T00:00:00.000Z")])
    connection = sqlite3.connect(tmp_path / "index.db")
    connection.execute(
        "INSERT INTO calls (session, seq, tool, ok) VALUES ('s1', 1, CAST(x'ff41' AS TEXT), 1)"
    )
    connection.commit()
    connection.close()
    result = invoke("report", "--dir", str(tmp_path))
    assert result.exit_code == 0 and "?A" in result.stdout


def test_an_index_with_the_right_version_and_no_tables_is_refused(tmp_path):
    connection = sqlite3.connect(tmp_path / "index.db")
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    connection.commit()
    connection.close()
    for args in ((), ("--json",)):
        result = invoke("report", "--dir", str(tmp_path), *args)
        assert result.exit_code == 2 and result.stdout == ""
        assert result.stderr == f"vetlayer: {UNUSABLE}\n"


def test_a_start_with_an_escape_sequence_is_printed_as_question_marks(tmp_path):
    write(tmp_path / "index.db", sessions=[("s1", "2026\x1b[2J\nx")])
    out = invoke("report", "--dir", str(tmp_path)).stdout
    assert "First session start: 2026?[2J?x\n" in out


def test_names_that_are_cut_to_the_same_text_print_in_full_and_the_others_are_cut(tmp_path):
    first, second = "a" * 70 + "one", "a" * 70 + "two"
    lone = "b" * 80
    calls = [
        ("s1", 1, first, 1, 0, None),
        ("s1", 2, second, 1, 0, None),
        ("s1", 3, lone, 1, 0, None),
    ]
    write(tmp_path / "index.db", sessions=[("s1", "2026-03-01T00:00:00.000Z")], calls=calls)
    out = invoke("report", "--dir", str(tmp_path)).stdout
    assert first in out and second in out
    assert lone not in out and "b" * 57 + "..." in out
    shown = [line.split()[0] for line in out.splitlines() if line.startswith("  aaa")]
    assert len(set(shown)) == len(shown) >= 2


PLANTED = "PLANTEDCAUSE\x1b[31m\nmore"


def test_a_cause_outside_the_fixed_set_is_printed_as_other_and_never_as_stored(tmp_path):
    write(
        tmp_path / "index.db",
        sessions=[("s1", "2026-03-01T00:00:00.000Z"), ("s2", "2026-03-02T00:00:00.000Z")],
        pairing=[("s1", PLANTED, "lost", 4, 1), ("s2", None, PLANTED, 1, 0)],
    )
    text = invoke("report", "--dir", str(tmp_path))
    data = invoke("report", "--dir", str(tmp_path), "--json")
    assert "PLANTED" not in text.stdout + text.stderr + data.stdout + data.stderr
    causes = json.loads(data.stdout)["pairing"]["causes"]
    assert causes == [
        {"side": "client", "cause": "other", "sessions": 1},
        {"side": "server", "cause": "lost", "sessions": 1},
        {"side": "server", "cause": "other", "sessions": 1},
    ]
    assert "a cause this version does not know" in text.stdout


def test_pairing_columns_of_the_wrong_type_leave_the_row_out_and_count_it(tmp_path):
    write(
        tmp_path / "index.db",
        sessions=[("s1", "2026-03-01T00:00:00.000Z"), ("s2", "2026-03-02T00:00:00.000Z")],
        pairing=[("s1", None, None, "many", 0), ("s2", None, None, -3, 0)],
    )
    result = invoke("report", "--dir", str(tmp_path), "--json")
    assert result.exit_code == 0
    assert (
        result.stderr == "vetlayer: Rows of the index left out because a value cannot be used: 2.\n"
    )
    assert json.loads(result.stdout)["pairing"]["sessions"] == 0


def test_a_row_with_more_unpaired_than_responses_or_a_huge_count_is_left_out(tmp_path):
    big = 2**63 - 1
    write(
        tmp_path / "index.db",
        sessions=[(f"s{n}", f"2026-03-0{n}T00:00:00.000Z") for n in range(1, 8)],
        pairing=[
            ("s1", None, None, 1, 5),
            ("s2", None, None, big, 0),
            ("s3", None, None, big, 0),
            ("s4", None, None, big, big),
            ("s5", None, None, 2**53 + 1, 0),
            ("s6", None, None, 2**53, 2**53),
            ("s7", None, None, 3, 3),
        ],
    )
    result = invoke("report", "--dir", str(tmp_path), "--json")
    assert (
        result.stderr == "vetlayer: Rows of the index left out because a value cannot be used: 5.\n"
    )
    found = json.loads(result.stdout)["pairing"]
    assert (found["sessions"], found["responses"], found["unpaired"]) == (2, 2**53 + 3, 2**53 + 3)


GOOD_ID = "s_" + "0" * 25 + "1"
WEIRD_IDS = [
    "id\x1b[31m-PLANTEDID",
    "id\nPLANTEDID",
    "P" * 100_000,
    b"PLANTEDID",
    None,
    12345,
    "s_\x1b[31m" + "A" * 21,  # 28 characters, one of them an escape
    "s_" + "0" * 25 + "1\n",  # a valid id and a newline
    GOOD_ID + "A",  # a valid id and one more valid character
]


def stopped_index(path):
    write(
        path / "index.db",
        sessions=[(sid, "2026-03-01T00:00:00.000Z") for sid in [*WEIRD_IDS, GOOD_ID]],
        pairing=[(sid, "keys", "lost", 2, 1) for sid in [*WEIRD_IDS, GOOD_ID]],
    )


def test_a_session_id_outside_the_recorders_format_never_reaches_any_output(tmp_path):
    stopped_index(tmp_path)
    text = invoke("report", "--dir", str(tmp_path))
    data = invoke("report", "--dir", str(tmp_path), "--json")
    for result in (text, data):
        assert "PLANTEDID" not in result.stdout + result.stderr
        assert "\x1b" not in result.stdout + result.stderr
    assert data.exit_code == 0
    stopped = json.loads(data.stdout)["pairing"]["stopped"]
    assert [row["session"] for row in stopped] == [GOOD_ID]
    assert json.loads(data.stdout)["pairing"]["sessions_stopped"] == 10


def test_a_hostile_id_is_a_left_out_row_only_where_the_output_leaves_it_out(tmp_path):
    stopped_index(tmp_path)
    text = invoke("report", "--dir", str(tmp_path))
    data = invoke("report", "--dir", str(tmp_path), "--json")
    assert text.stderr == ""
    assert data.stderr == (
        "vetlayer: Rows of the index left out because a value cannot be used: 9.\n"
    )


def test_the_stopped_list_is_in_ascending_id_order(tmp_path):
    ids = [f"s_{n:026d}" for n in (5, 3, 9, 1)]
    write(
        tmp_path / "index.db",
        sessions=[(sid, "2026-03-01T00:00:00.000Z") for sid in ids],
        pairing=[(sid, "keys", None, 1, 0) for sid in ids],
    )
    stopped = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)["pairing"][
        "stopped"
    ]
    assert [row["session"] for row in stopped] == sorted(ids)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can search any directory")
@pytest.mark.parametrize("mode", [0o600, 0o400, 0o000])
@pytest.mark.parametrize("flags", [(), ("--json",)])
def test_a_directory_that_cannot_be_searched_is_a_fixed_refusal(tmp_path, mode, flags):
    folder = tmp_path / "locked-PLANTEDDIR"
    folder.mkdir()
    folder.chmod(mode)
    try:
        result = invoke("report", "--dir", str(folder), *flags)
    finally:
        folder.chmod(0o700)
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {CANNOT_READ}\n"
