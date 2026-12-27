"""`vetlayer report --client NAME`: the refusals, the filter in every section, the count of
sessions with no recorded client, and the output over the committed bike shop sessions."""

import json
import re
import shutil
import sqlite3
from pathlib import Path

import pytest
from report_sessions import hand_index, run, shop_sessions, started
from test_cli import invoke, plain_env

import vetlayer.report as report_module
from vetlayer.report import (
    CLIENT_USAGE,
    ClientError,
    Source,
    build_data,
    last_call_errors,
    make_report,
    never_called,
    pairing,
    render_json,
    render_text,
    repeated_calls,
    sequences,
    session_count,
    tool_rows,
    totals,
    writes_without_read,
)

HERE = Path(__file__).parent
COMMITTED = HERE / "fixtures" / "sessions" / "bikeshop"
GOLDEN = HERE / "fixtures" / "report"


def report(directory, *args):
    return invoke("report", "--dir", str(directory), *args)


# The refusals


@pytest.mark.parametrize(
    "value",
    [
        "",
        "a" * 65,
        "bad\x01name",
        " leading",
        "caf\u00e9",
        "trail\n",
        "-dash",
        "tab\there",
        "x" * 300,
    ],
)
def test_a_name_the_recorder_could_not_have_written_is_refused_without_echo(tmp_path, value):
    shop_sessions(tmp_path)
    result = report(tmp_path, "--client", value)
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {CLIENT_USAGE}\n"
    assert len(value.strip()) < 2 or value.strip() not in result.stdout + result.stderr
    assert not (tmp_path / "index.db").exists()


def test_the_refusal_is_the_same_with_json_and_with_a_window(tmp_path):
    shop_sessions(tmp_path)
    result = report(tmp_path, "--client", "\u00e9", "--json", "--since", "2026-03-02")
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {CLIENT_USAGE}\n"
    assert not (tmp_path / "index.db").exists()


def test_a_name_at_the_limit_is_accepted(tmp_path):
    shop_sessions(tmp_path)
    for name in ("a" * 64, "9 ._/+()-", "bike-client"):
        assert report(tmp_path, "--client", name).exit_code == 0


def test_the_usage_sentence_states_the_form_and_the_form_is_the_recorders(tmp_path):
    assert "1 to 64" in CLIENT_USAGE and "letter or digit" in CLIENT_USAGE
    from vetlayer.record import is_plain_identity

    for value in ("ok", "a" * 64, "a" * 65, "", " a", "a\x00", "\u00e9", "a b.c_d/e+f(g)-h"):
        try:
            make_report(tmp_path, client=value)
            accepted = True
        except ClientError:
            accepted = False
        assert accepted == is_plain_identity(value), value


def test_the_client_given_twice_is_refused_before_the_index_is_opened(tmp_path):
    shop_sessions(tmp_path)
    result = report(tmp_path, "--client", "bike-client", "--client", "bike-client")
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == "vetlayer: --client may be given once.\n"
    assert not (tmp_path / "index.db").exists()


def test_the_option_is_hidden_from_the_help():
    result = invoke("report", "--help")
    assert result.exit_code == 0
    assert "--client" not in result.stdout


def test_the_help_of_a_process_does_not_list_the_option():
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-m", "vetlayer", "report", "--help"],
        capture_output=True,
        text=True,
        env=plain_env(),
        check=True,
    )
    assert "--client" not in done.stdout


# The filter in every section

A1 = "s_" + "A" * 26
A2 = "s_" + "C" * 26
B = "s_" + "B" * 26
N = "s_" + "D" * 26
N2 = "s_" + "E" * 26


def day(n):
    return f"2026-03-{n:02d}T00:00:00.000Z"


def sample(tool_of):
    """The calls of one three-call-plus session, named by `tool_of`."""
    return [
        (1, tool_of("put"), 1, 1, "h1"),
        (2, tool_of("get"), 1, 0, "h2"),
        (3, tool_of("get"), 1, 0, "h2"),
        (4, tool_of("get"), 0, 0, "h3"),
    ]


def tables(only=None):
    """Sessions A1, A2 (client alpha), B (beta) and N, N2 (no client); `only` keeps the sessions
    of the given ids. Every session has calls, listings and a pairing stop of its own."""
    sessions = [
        (A1, day(1)),
        (A2, day(3)),
        (B, day(2)),
        (N, day(2)),
        (N2, day(4)),
    ]
    prefix = {A1: "a", A2: "a", B: "b", N: "n", N2: "n"}
    calls = []
    for sid, _ in sessions:
        who = prefix[sid]
        for seq, name, ok, write, args in sample(lambda kind, who=who: f"{who}_{kind}"):
            calls.append((sid, seq, name, ok, write, args))
        if sid == A2:
            calls.append((sid, 5, "a_get", 0, 0, "h3"))
    listings = [
        (A1, "a_put"),
        (A1, "a_get"),
        (A1, "a_unused"),
        (A2, "a_other"),
        (B, "b_put"),
        (B, "b_unused"),
        (N, "n_unused"),
        (N2, "n_get"),
    ]
    stops = {
        A1: ("lost", None, 4, 2),
        A2: (None, None, 2, 0),
        B: (None, "keys", 6, 1),
        N: ("parse", None, 3, 3),
        N2: (None, "lost", 1, 0),
    }
    if only is not None:
        sessions = [row for row in sessions if row[0] in only]
        calls = [row for row in calls if row[0] in only]
        listings = [row for row in listings if row[0] in only]
        stops = {key: value for key, value in stops.items() if key in only}
    return {"sessions": sessions, "calls": calls, "listings": listings, "pairing": stops}


def set_clients(path, clients):
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            "UPDATE sessions SET client = ? WHERE id = ?",
            [(name, sid) for sid, name in clients.items()],
        )
        connection.commit()
    finally:
        connection.close()


CLIENTS = {A1: "alpha", A2: "alpha", B: "beta"}
OPENED: list = []


@pytest.fixture(autouse=True)
def close_connections():
    yield
    for connection in OPENED:
        connection.close()
    OPENED.clear()


def source(tmp_path, since=None, client=None, only=None):
    path = hand_index(tmp_path / f"index{len(OPENED)}.db", **tables(only))
    set_clients(path, {k: v for k, v in CLIENTS.items() if only is None or k in only})
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    return Source(connection, since, client)


SECTIONS = {
    "totals": totals,
    "tools": tool_rows,
    "pairs": lambda src: sequences(src, 2),
    "triples": lambda src: sequences(src, 3),
    "ending": last_call_errors,
    "writes": writes_without_read,
    "never": never_called,
    "repeats": repeated_calls,
    "pairing": pairing,
}


def settled(value):
    """A section without the count of sessions with no recorded client."""
    if isinstance(value, dict):
        return {k: v for k, v in value.items() if k != "sessions_without_client_name"}
    return value


@pytest.mark.parametrize("name", list(SECTIONS))
def test_a_section_counts_only_the_sessions_of_the_client(tmp_path, name):
    section = SECTIONS[name]
    mine = settled(section(source(tmp_path, client="alpha", only={A1, A2})))
    everything = settled(section(source(tmp_path)))
    filtered = settled(section(source(tmp_path, client="alpha")))
    assert filtered == mine
    assert mine != everything  # the other sessions would have changed the section
    assert mine not in ([], {}) and mine != section(source(tmp_path, client="nobody"))


@pytest.mark.parametrize("name", list(SECTIONS))
def test_a_section_of_a_client_with_no_session_is_empty(tmp_path, name):
    nobody = SECTIONS[name](source(tmp_path, client="nobody"))
    nothing = SECTIONS[name](source(tmp_path, only=set()))
    assert settled(nobody) == settled(nothing)


def test_the_filter_and_the_window_combine(tmp_path):
    src = source(tmp_path, since=day(2), client="alpha")
    assert totals(src)["sessions"] == 1 and totals(src)["tool_calls"] == 5
    assert sorted(never_called(src)["tools"]) == ["a_other"]


def test_a_window_alone_still_counts_every_client(tmp_path):
    assert totals(source(tmp_path, since=day(2)))["sessions"] == 4


def test_the_session_count_is_of_the_window_and_the_client(tmp_path):
    assert session_count(source(tmp_path)) == 5
    assert session_count(source(tmp_path, client="alpha")) == 2
    assert session_count(source(tmp_path, since=day(2), client="alpha")) == 1
    assert session_count(source(tmp_path, client="nobody")) == 0


def test_the_totals_carry_the_count_only_with_a_client(tmp_path):
    assert "sessions_without_client_name" not in totals(source(tmp_path))
    assert totals(source(tmp_path, client="alpha"))["sessions_without_client_name"] == 2
    keys = list(totals(source(tmp_path, client="alpha")))
    assert keys[-1] == "sessions_without_client_name"


def test_the_sessions_without_a_client_are_counted_in_the_window_only(tmp_path):
    assert totals(source(tmp_path, client="alpha"))["sessions_without_client_name"] == 2
    assert (
        totals(source(tmp_path, since=day(3), client="alpha"))["sessions_without_client_name"] == 1
    )
    assert (
        totals(source(tmp_path, since=day(5), client="alpha"))["sessions_without_client_name"] == 0
    )
    # sessions of another client are left out and not counted
    assert totals(source(tmp_path, client="beta"))["sessions_without_client_name"] == 2
    assert totals(source(tmp_path, client="nobody"))["sessions_without_client_name"] == 2


def test_the_name_is_a_bound_value_never_part_of_the_sql(tmp_path):
    hostile = "x' OR '1'='1"
    assert totals(source(tmp_path, client=hostile))["sessions"] == 0
    assert totals(source(tmp_path, client="alpha' --"))["sessions"] == 0
    from pathlib import Path as P

    text = P(report_module.__file__).read_text()
    assert "(?1" not in text
    sql = re.findall(r'"(SELECT[^"]*)"', text)
    assert sql and not any("{" in line and "client" in line.lower() for line in sql)


def test_the_match_is_exact_with_no_pattern_and_no_folding(tmp_path):
    for name in ("Alpha", "alpha ", "alph", "alpha%", "al_ha", "alp*", "ALPHA"):
        src = source(tmp_path, client=name)
        assert totals(src)["sessions"] == 0 and totals(src)["tool_calls"] == 0, name
        assert build_data(src, "/x") == report_module.empty_data(
            None, Path("/x"), name, totals(src)["sessions_without_client_name"]
        ), name
    assert totals(source(tmp_path, client="alpha"))["sessions"] == 2


def test_a_client_that_is_not_text_is_skipped_and_counted(tmp_path):
    path = hand_index(tmp_path / "odd.db", **tables())
    set_clients(path, CLIENTS)
    connection = sqlite3.connect(path)
    connection.execute("UPDATE sessions SET client = ? WHERE id = ?", (b"\x00blob", N))
    connection.commit()
    connection.close()
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    src = Source(connection, None, "alpha")
    head = totals(src)
    assert head["sessions"] == 2 and head["sessions_without_client_name"] == 1
    build_data(src, "/somewhere")
    assert src.skipped == 1
    plain = Source(sqlite3.connect(path), None, None)
    OPENED.append(plain.connection)
    build_data(plain, "/somewhere")
    assert plain.skipped == 0


# The report as a whole


def test_a_session_without_a_client_is_left_out_and_counted(tmp_path):
    from report_sessions import day as moment

    one = started(tmp_path, moment(1), client={"name": "alpha", "version": "1"})
    run(one, "list_tickets", {"status": "open"})
    one.close("close")
    two = started(tmp_path, moment(2), client={"name": "beta", "version": "1"})
    run(two, "get_customers", {})
    two.close("close")
    three = started(tmp_path, moment(3), client=False)
    run(three, "get_customers", {})
    run(three, "get_customers", {})
    three.close("close")
    four = started(tmp_path, moment(4), client={"name": "alpha", "version": "1"})
    run(four, "get_customers", {})
    four.close("close")

    data = json.loads(report(tmp_path, "--client", "alpha", "--json").stdout)
    assert data["client"] == "alpha"
    assert data["totals"]["sessions"] == 2 and data["totals"]["tool_calls"] == 2
    assert data["totals"]["sessions_without_client_name"] == 1
    assert [row["tool"] for row in data["tools"]] == ["get_customers", "list_tickets"]
    text = report(tmp_path, "--client", "alpha").stdout
    assert text.splitlines()[1] == (
        "Sessions recorded for the client alpha: 2. "
        "Sessions with no recorded client name, left out: 1."
    )
    windowed = report(tmp_path, "--client", "alpha", "--since", "2026-03-04").stdout
    assert (
        "Sessions recorded for the client alpha: 1. Sessions with no recorded client name, left "
        "out: 0." in windowed
    )


def test_the_line_sits_directly_under_the_first_lines(tmp_path):
    shop_sessions(tmp_path)
    plain = report(tmp_path, "--client", "bike-client", "--since", "2026-03-05").stdout.split("\n")
    assert plain[0] == "VetLayer report"
    assert plain[1].startswith("Window: ") and plain[2].startswith(
        "Sessions recorded for the client "
    )
    assert plain[3] == "" and plain[4] == "1. Totals"


def test_the_text_without_a_client_is_unchanged(tmp_path):
    shop_sessions(tmp_path)
    data = json.loads(report(tmp_path, "--json").stdout)
    assert "client" not in data and "sessions_without_client_name" not in data["totals"]
    assert "Sessions recorded for the client" not in report(tmp_path).stdout


def folder_of(directory):
    return str((directory / "sessions").resolve())


def other_clients(tmp_path):
    """Two sessions of another client and one without a client."""
    from report_sessions import day as moment

    for number in (1, 2):
        session = started(tmp_path, moment(number), client={"name": "beta", "version": "1"})
        run(session, "get_customers", {})
        session.close("close")
    session = started(tmp_path, moment(3), client=False)
    run(session, "get_customers", {})
    session.close("close")


def test_no_session_of_the_client_says_so_and_does_not_deny_the_other_sessions(tmp_path):
    other_clients(tmp_path)
    result = report(tmp_path, "--client", "alpha")
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (
        f"No recorded session in {folder_of(tmp_path)} has the recorded client name alpha.\n"
        "Sessions recorded for the client alpha: 0. "
        "Sessions with no recorded client name, left out: 1.\n"
    )


def test_the_same_with_a_window(tmp_path):
    other_clients(tmp_path)
    result = report(tmp_path, "--client", "alpha", "--since", "2026-03-02")
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (
        f"No recorded session in {folder_of(tmp_path)} with a last recorded event at or after "
        "2026-03-02T00:00:00.000Z has the recorded client name alpha.\n"
        "Sessions recorded for the client alpha: 0. "
        "Sessions with no recorded client name, left out: 1.\n"
    )


def test_a_folder_with_no_sessions_at_all_says_the_same(tmp_path):
    (tmp_path / "sessions").mkdir()
    result = report(tmp_path, "--client", "alpha")
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (
        f"No recorded session in {folder_of(tmp_path)} has the recorded client name alpha.\n"
        "Sessions recorded for the client alpha: 0. "
        "Sessions with no recorded client name, left out: 0.\n"
    )


def test_a_folder_with_no_sessions_directory_says_the_same(tmp_path):
    result = report(tmp_path, "--client", "alpha")
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout.startswith(
        f"No recorded session in {folder_of(tmp_path)} has the recorded client name alpha.\n"
    )
    assert result.stdout.endswith("left out: 0.\n")
    assert not (tmp_path / "index.db").exists()


def test_the_json_of_no_session_of_the_client(tmp_path):
    other_clients(tmp_path)
    data = json.loads(report(tmp_path, "--client", "alpha", "--json").stdout)
    assert data["client"] == "alpha" and data["totals"]["sessions"] == 0
    assert data["totals"]["sessions_without_client_name"] == 1 and data["tools"] == []


def test_without_a_client_the_two_sentences_of_an_empty_report_are_unchanged(tmp_path):
    (tmp_path / "sessions").mkdir()
    folder = folder_of(tmp_path)
    assert report(tmp_path).stdout == f"No recorded sessions in {folder}.\n"
    assert report(tmp_path, "--since", "2026-03-02").stdout == (
        f"No recorded session in {folder} has a last recorded event at or after "
        "2026-03-02T00:00:00.000Z.\n"
    )


# The committed bike shop sessions


@pytest.fixture
def copy(tmp_path):
    target = tmp_path / "bikeshop"
    shutil.copytree(COMMITTED, target)
    return target


def test_the_committed_sessions_hold_one_client_name(copy):
    data = json.loads(report(copy, "--client", "bikeshop-script", "--json").stdout)
    assert data["totals"]["sessions"] == 4 and data["totals"]["sessions_without_client_name"] == 0


def test_the_text_report_for_the_committed_client_matches_its_golden(copy):
    result = report(copy, "--client", "bikeshop-script")
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (GOLDEN / "bikeshop_sessions_client.txt").read_text()


def test_the_json_report_for_the_committed_client_matches_its_golden(copy):
    result = report(copy, "--client", "bikeshop-script", "--json")
    assert result.exit_code == 0 and result.stderr == ""
    folder = json.dumps(str((copy / "sessions").resolve()))
    assert (
        result.stdout.replace(folder, '"<directory>"')
        == (GOLDEN / "bikeshop_sessions_client.json").read_text()
    )


def test_the_filtered_report_is_the_whole_report_plus_the_two_additions(copy):
    plain = report(copy).stdout.split("\n")
    filtered = report(copy, "--client", "bikeshop-script").stdout.split("\n")
    line = (
        "Sessions recorded for the client bikeshop-script: 4. "
        "Sessions with no recorded client name, left out: 0."
    )
    assert filtered[1] == line and filtered[:1] + filtered[2:] == plain
    whole = json.loads(report(copy, "--json").stdout)
    kept = json.loads(report(copy, "--client", "bikeshop-script", "--json").stdout)
    assert kept.pop("client") == "bikeshop-script"
    assert kept["totals"].pop("sessions_without_client_name") == 0
    assert kept == whole


def test_another_client_name_gives_no_session_of_the_committed_ones(copy):
    for name in ("Bikeshop-script", "bikeshop-script ", "bikeshop"):
        data = json.loads(report(copy, "--client", name, "--json").stdout)
        assert data["totals"]["sessions"] == 0, name


def test_reporting_for_a_client_does_not_write_under_the_committed_folder(copy):
    before = sorted(path.name for path in COMMITTED.rglob("*"))
    report(copy, "--client", "bikeshop-script")
    assert sorted(path.name for path in COMMITTED.rglob("*")) == before


def test_render_functions_take_the_data_with_or_without_the_client_keys():
    empty = report_module.empty_data(None, Path("/x"))
    assert "client" not in empty
    with_client = report_module.empty_data(None, Path("/x"), "alpha", 3)
    assert with_client["client"] == "alpha"
    assert with_client["totals"]["sessions_without_client_name"] == 3
    assert render_text(with_client).splitlines()[1] == (
        "Sessions recorded for the client alpha: 0. "
        "Sessions with no recorded client name, left out: 3."
    )
    assert json.loads(render_json(with_client))["client"] == "alpha"


# A declared column does not change what "exact" means

DECLARATIONS = {
    "nocase": "client TEXT COLLATE NOCASE",
    "rtrim": "client TEXT COLLATE RTRIM",
    "integer": "client INTEGER",
}


def redeclared(path, declaration):
    """The index at `path` with the `client` column of `sessions` declared as `declaration`."""
    connection = sqlite3.connect(path)
    try:
        (sql,) = connection.execute("SELECT sql FROM sqlite_master WHERE name = 'sessions'")
        connection.execute("ALTER TABLE sessions RENAME TO old_sessions")
        connection.execute(sql[0].replace("client TEXT", declaration, 1))
        connection.execute("INSERT INTO sessions SELECT * FROM old_sessions")
        connection.execute("DROP TABLE old_sessions")
        connection.commit()
    finally:
        connection.close()


def guard_rows(path, sids):
    """The guard on in each session of `sids`, with a tool list, one line refused outside the
    calls and one guarded tool that is not listed, both told apart by the session."""
    connection = sqlite3.connect(path)
    try:
        for sid, cause, name in zip(sids, ("used", "cap", "expired"), "xyz", strict=True):
            connection.execute("UPDATE sessions SET guard = 1, tool_lists = 1 WHERE id = ?", (sid,))
            connection.execute("INSERT INTO guard_other VALUES (?, ?, 1)", (sid, cause))
            connection.execute(
                "INSERT INTO guarded_tools VALUES (?, ?, 0)", (sid, f"{name}_retired")
            )
        connection.commit()
    finally:
        connection.close()


def declared_source(tmp_path, kind, clients, client):
    path = hand_index(tmp_path / f"declared-{kind}.db", **tables())
    set_clients(path, clients)
    guard_rows(path, (A1, A2, B))
    redeclared(path, DECLARATIONS[kind])
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    return Source(connection, None, client)


@pytest.mark.parametrize(
    ("kind", "other", "name"),
    [("nocase", "Alpha", "alpha"), ("rtrim", "alpha ", "alpha"), ("integer", 7, "7")],
)
def test_the_declaration_of_the_column_cannot_widen_the_match(tmp_path, kind, other, name):
    clients = {A1: "alpha", A2: "alpha", B: other}
    if kind == "integer":
        clients = {A1: 7, A2: "alpha", B: "beta"}
        mine = {A1}
    else:
        mine = {A1, A2}
    data = build_data(declared_source(tmp_path, kind, clients, name), "/x")
    expected = report_module.empty_data(None, Path("/x"), name, 2)
    if kind == "integer":
        assert data == expected  # a row that is not text is never matched
        return
    assert data["totals"]["sessions"] == len(mine)
    assert {row["tool"] for row in data["tools"]} == {"a_put", "a_get"}
    assert data["totals"]["tool_calls"] == 9
    assert data["never_called"]["tools"] == ["a_other", "a_unused"]
    guard = data["guard"]
    assert guard["sessions"] == 2
    assert [row["cause"] for row in guard["refused_outside_calls"]] == ["cap", "used"]
    named = [row["tool"] for row in guard["guarded_not_listed"]["tools"]]
    assert named == ["x_retired", "y_retired"]


def test_a_client_of_another_type_is_not_matched_beside_a_session_that_is(tmp_path):
    """A schema written over the file can say INTEGER over a stored text: SQLite then finds the
    number 7 and the text "7" equal to the client "7", and only the text is a recorded name."""
    path = hand_index(tmp_path / "mixed.db", **tables())
    guard_rows(path, (A1, A2, B))
    redeclared(path, "client")
    set_clients(path, {A1: 7, A2: "7", B: "beta"})
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA writable_schema = ON")
    connection.execute(
        "UPDATE sqlite_master SET sql = replace(sql, ' client,', ' client INTEGER,')"
        " WHERE name = 'sessions'"
    )
    connection.commit()
    connection.close()
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    stored = connection.execute(
        "SELECT id, typeof(client) FROM sessions WHERE client = '7' ORDER BY id"
    )
    assert stored.fetchall() == [(A1, "integer"), (A2, "text")]
    data = build_data(Source(connection, None, "7"), "/x")
    assert data["totals"]["sessions"] == data["guard"]["sessions"] == 1
    assert data["guard"]["refused_outside_calls"] == [{"cause": "cap", "count": 1}]
    assert data["guard"]["guarded_not_listed"]["tools"] == [{"tool": "y_retired", "sessions": 1}]


def test_an_integer_client_is_left_out_by_the_count_and_never_matched(tmp_path):
    clients = {A1: 7, A2: "alpha", B: "beta"}
    src = declared_source(tmp_path, "integer", clients, "7")
    assert totals(src)["sessions"] == 0 and totals(src)["tool_calls"] == 0
    build_data(src, "/x")
    assert src.skipped == 1


def test_an_empty_client_is_another_client(tmp_path):
    path = hand_index(tmp_path / "empty.db", **tables())
    set_clients(path, {**CLIENTS, N: ""})
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    head = totals(Source(connection, None, "alpha"))
    assert head["sessions"] == 2 and head["sessions_without_client_name"] == 1  # N2 only
    for name in ("alpha", "a", "0", "a b"):
        assert totals(Source(connection, None, name))["sessions"] <= 2
    with pytest.raises(ClientError):
        make_report(tmp_path, client="")


# The names a recording holds


def test_a_client_whose_name_the_recorder_wrote_as_a_marker_has_no_recorded_name(tmp_path):
    from report_sessions import day as moment

    named = started(tmp_path, moment(1), client={"name": "alpha", "version": "1"})
    run(named, "get_customers", {})
    named.close("close")
    marked = started(tmp_path, moment(2), client={"name": "Bike Caf\u00e9 Till", "version": "2.0"})
    run(marked, "get_customers", {})
    marked.close("close")
    result = report(tmp_path, "--client", "alpha")
    assert result.stdout.splitlines()[1] == (
        "Sessions recorded for the client alpha: 1. "
        "Sessions with no recorded client name, left out: 1."
    )
    data = json.loads(report(tmp_path, "--client", "alpha", "--json").stdout)
    assert data["totals"]["sessions_without_client_name"] == 1
    assert "sessions_without_client" not in data["totals"]


# The whole name is printed


def test_two_long_names_that_differ_at_the_end_print_differently(tmp_path):
    first, second = "a" * 57 + "1234567", "a" * 57 + "7654321"
    lines = []
    for name in (first, second):
        assert len(name) == 64
        data = report_module.empty_data(None, Path("/x"), name, 0)
        text = render_text(data)
        assert name in text.splitlines()[0]
        lines.append(text)
    assert lines[0] != lines[1]
    path = hand_index(tmp_path / "long.db", **tables())
    set_clients(path, {A1: first, A2: second, B: "..." + "b" * 61})
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    for name in (first, second):
        text = render_text(build_data(Source(connection, None, name), "/x"))
        assert text.splitlines()[1].startswith(f"Sessions recorded for the client {name}: 1.")
