"""The recorded bike-shop sessions in `tests/fixtures/sessions/bikeshop/`: the regression suite
for the session recorder, the index and (next) the report.

The committed files are never written to here: tests that need a writable directory copy them
first, and a guard at the end of the module fails if anything under `tests/fixtures/sessions/`
changed while it ran.
"""

import getpass
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import sqlite3
import sys
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

import anyio
import pytest
from test_cli import invoke

from vetlayer.index import open_index, reindex
from vetlayer.record import Allowlist

ROOT = Path(__file__).resolve().parent.parent
SESSIONS = ROOT / "tests" / "fixtures" / "sessions"
COMMITTED = SESSIONS / "bikeshop"
SERVER_PATH = ROOT / "examples" / "bikeshop" / "server.py"
SCRIPT_PATH = SESSIONS / "record_bikeshop.py"
EXPECTED_INDEX = COMMITTED / "expected_index.json"

# The fields that legitimately differ between two recordings of the same script, and why. A
# recording is compared with the committed one after each of these is replaced by a constant;
# every other field must be equal.
VARYING = {
    "t": "the wall-clock time of the event",
    "session": "the session id is random and time-ordered",
    "ms": "the time the server took to answer",
    "vetlayer": "the package version in `session_start`, which changes at every release",
}
PLACEHOLDER = "<varies>"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return load_module("record_bikeshop", SCRIPT_PATH)


@pytest.fixture(scope="module")
def server():
    return load_module("bikeshop_server_for_fixture_tests", SERVER_PATH)


def snapshot() -> dict[str, str]:
    """Every file under the sessions folder, ignored ones too, with a digest of its bytes."""
    found = {}
    for path in sorted(SESSIONS.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            found[str(path.relative_to(SESSIONS))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


@pytest.fixture(scope="module", autouse=True)
def committed_files_are_left_alone():
    before = snapshot()
    yield
    assert snapshot() == before, "a test wrote to tests/fixtures/sessions/"


@pytest.fixture(scope="module")
def recorded(script, tmp_path_factory):
    out = tmp_path_factory.mktemp("recorded") / "dir"
    return out, script.record_all(out)


def read_events(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def committed_paths() -> list[Path]:
    return sorted((COMMITTED / "sessions").glob("*.jsonl"))


def tool_calls(events: list[dict]) -> list[str]:
    return [e["tool"] for e in events if e["kind"] == "request" and e["method"] == "tools/call"]


def script_of(events: list[dict], script, server) -> str:
    """The name of the script that produced `events`, from the tools it called."""
    listed = {t.name for t in anyio.run(server.mcp.list_tools)}
    names = [
        name
        for name, steps in script.SCRIPTS.items()
        if [s.tool if s.tool in listed else "<unlisted>" for s in steps if hasattr(s, "tool")]
        == tool_calls(events)
    ]
    assert len(names) == 1, f"the session matches {names}"
    return names[0]


def by_script(paths: list[Path], script, server) -> dict[str, list[dict]]:
    return {script_of(events, script, server): events for events in map(read_events, paths)}


def normalised(events: list[dict]) -> list[dict]:
    return [{k: (PLACEHOLDER if k in VARYING else v) for k, v in event.items()} for event in events]


# What each recording script is for


def test_the_script_records_config_salt_and_four_sessions(recorded, script):
    out, files = recorded
    assert sorted(files) == ["blind_write", "discover", "retry", "triage"]
    assert sorted(p.name for p in out.iterdir()) == ["config.toml", "salt", "sessions"]
    assert out.joinpath("salt").read_bytes() == script.FIXTURE_SALT
    assert len(script.FIXTURE_SALT) == 32
    assert sorted(out.joinpath("sessions").iterdir()) == sorted(files.values())


def test_the_script_takes_one_argument_and_refuses_a_used_directory(script, tmp_path):
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "s_x.jsonl").write_text("{}\n")
    with pytest.raises(SystemExit) as refused:
        script.main([str(tmp_path)])
    assert refused.value.code == 2
    with pytest.raises(SystemExit) as refused:
        script.main([])
    assert refused.value.code == 2


@pytest.mark.parametrize("name", ["salt", "config.toml"])
def test_the_script_never_replaces_a_salt_or_a_config(script, tmp_path, capsys, name):
    (tmp_path / name).write_bytes(b"mine")
    with pytest.raises(SystemExit) as refused:
        script.main([str(tmp_path)])
    assert refused.value.code == 2
    assert (tmp_path / name).read_bytes() == b"mine"
    assert not (tmp_path / "sessions").exists()
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and str(tmp_path) not in err


def test_the_committed_config_is_the_one_the_script_writes(recorded):
    out, _ = recorded
    assert (COMMITTED / "config.toml").read_bytes() == (out / "config.toml").read_bytes()


def test_the_committed_folder_holds_what_a_recording_directory_holds_and_a_readme():
    assert sorted(p.name for p in COMMITTED.iterdir()) == [
        "README.md",
        "config.toml",
        "expected_index.json",
        "sessions",
    ]
    assert len(committed_paths()) == 4


def test_the_keep_list_names_only_enum_like_arguments(script):
    config = tomllib.loads((COMMITTED / "config.toml").read_text())
    assert set(config) == {"record"}
    keep = config["record"]["keep"]
    assert keep == script.KEEP
    Allowlist.parse(keep)
    assert {entry.rpartition(":")[2] for entry in keep} <= {
        "args.status",
        "args.priority",
    }


# Re-recording gives the same sessions


def test_a_new_recording_equals_the_committed_one_but_for_the_varying_fields(
    recorded, script, server
):
    _, files = recorded
    fresh = by_script(sorted(files.values()), script, server)
    committed = by_script(committed_paths(), script, server)
    assert sorted(fresh) == sorted(committed) == sorted(script.SCRIPTS)
    for name in script.SCRIPTS:
        assert normalised(fresh[name]) == normalised(committed[name]), name


def test_the_session_id_appears_only_in_the_session_field_and_the_file_name():
    for path in committed_paths():
        text = path.read_text()
        events = read_events(path)
        assert {e["session"] for e in events} == {path.stem}
        assert text.count(path.stem) == len(events)


# Shape


@pytest.mark.parametrize("path", committed_paths(), ids=lambda p: "session")
def test_each_file_is_one_whole_paired_clean_session(path, server):
    events = read_events(path)
    assert [e["seq"] for e in events] == list(range(len(events)))
    assert events[0]["kind"] == "session_start"
    assert events[0]["transport"] == "stdio"
    assert [e["kind"] for e in events].count("session_start") == 1
    end = events[-1]
    assert end["kind"] == "session_end"
    assert end["reason"] == "close"
    assert end["dropped"] == 0
    assert end["lost"] == {"client": 0, "server": 0}
    assert end["pairing_stopped"] == {"client": None, "server": None}
    assert all("unpaired" not in e for e in events)
    requests = [e for e in events if e["kind"] == "request"]
    responses = [e for e in events if e["kind"] == "response"]
    assert end["requests"] == len(requests) == end["responses"] == len(responses)
    assert {r["id"] for r in requests} == {r["id"] for r in responses}

    listing = next(e for e in events if e["kind"] == "tools")
    listed = {t["name"]: t["class"] for t in listing["tools"]}
    assert set(listed) == {t.name for t in anyio.run(server.mcp.list_tools)}
    for request in requests:
        if request["method"] != "tools/call":
            continue
        if request["tool"] == "<unlisted>":
            assert "class" not in request
        else:
            assert request["class"] in ("read", "write")
            assert request["class"] == listed[request["tool"]]


def test_the_client_identity_is_the_scripts(script):
    for path in committed_paths():
        start = next(e for e in read_events(path) if "client" in e)
        assert start["method"] in ("initialize", "server/discover")
        assert start["client"] == {"name": "bikeshop-script", "version": script.CLIENT_VERSION}


# Redaction


def strings_in(value: Any, keys: bool = False) -> Iterator[str]:
    """The string values in `value`, and with `keys` the keys of its objects too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if keys:
                yield key
            yield from strings_in(item, keys)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from strings_in(item, keys)


def kept_values(script) -> set[tuple[str, str, str]]:
    """(tool, argument, value) for each value the scripts send at a path on the keep list."""
    allowed = Allowlist.parse(script.KEEP).entries
    found = set()
    for steps in script.SCRIPTS.values():
        for step in steps:
            for key, value in getattr(step, "arguments", {}).items():
                if (step.tool, ("args", key)) in allowed or ("*", ("args", key)) in allowed:
                    found.add((step.tool, key, value))
    return found


def outside_strings(script, server) -> set[str]:
    """Every string the server can send or the scripts send, from the code that holds them."""
    found = set(strings_in(server.CUSTOMERS)) | set(strings_in(server.TICKETS))
    found |= {t.description for t in anyio.run(server.mcp.list_tools)}
    for call in (lambda: server._ticket(987654), lambda: server.get_customer_by_id(987654)):
        with pytest.raises(Exception) as raised:
            call()
        found.add(str(raised.value))
    for steps in script.SCRIPTS.values():
        for step in steps:
            found |= set(strings_in(getattr(step, "arguments", {})))
            found.add(getattr(step, "uri", ""))
            found.add(getattr(step, "tool", ""))
    found -= set(server_tool_names(server))
    found.discard("")
    return found


def server_tool_names(server) -> list[str]:
    return [t.name for t in anyio.run(server.mcp.list_tools)]


def committed_text() -> dict[str, str]:
    return {
        str(p.relative_to(COMMITTED)): p.read_text()
        for p in sorted(COMMITTED.rglob("*"))
        if p.is_file()
    }


def test_no_value_a_peer_chose_is_in_the_files_except_the_kept_ones(script, server):
    kept = {value for _, _, value in kept_values(script)}
    assert kept, "the scripts send nothing at a kept path"
    forbidden = outside_strings(script, server) - kept
    assert len(forbidden) > 20
    for name, text in committed_text().items():
        if name == "README.md":
            continue
        for value in forbidden:
            assert value not in text, f"{value!r} is in {name}"


def test_every_number_and_string_in_a_call_is_a_marker_unless_its_path_is_kept(script):
    allowed = Allowlist.parse(script.KEEP).entries
    kept = {value for _, _, value in kept_values(script)}
    for path in committed_paths():
        events = read_events(path)
        declared = next(e for e in events if e["kind"] == "tools")["params"]
        for event in events:
            if event["kind"] == "request" and event["method"] == "tools/call":
                for key, value in event.get("args", {}).items():
                    if key == "<redacted:key>":
                        assert type(value) is int  # a count of undeclared keys
                        continue
                    assert event["tool"] != "<unlisted>"
                    assert key in declared[event["tool"]]
                    on_list = (event["tool"], ("args", key)) in allowed
                    if on_list:
                        assert value in kept
                    else:
                        assert type(value) is str and value.startswith("<redacted"), (key, value)
            if event["kind"] == "response":
                if "result" in event:
                    assert type(event["result"]) is str and event["result"].startswith("<redacted")
                if "error" in event:
                    message = event["error"]["message"]
                    assert type(message) is str and message.startswith("<redacted")


def test_the_sessions_folder_holds_only_session_files():
    entries = list((COMMITTED / "sessions").iterdir())
    assert entries
    for entry in entries:
        assert entry.is_file()
        assert re.fullmatch(r"s_[0-9A-Z]+\.jsonl", entry.name), entry.name


def test_kept_values_appear_and_only_at_their_path(script, server):
    kept = kept_values(script)
    values = {value for _, _, value in kept}
    seen = set()
    for path in committed_paths():
        events = read_events(path)
        for event in events:
            at_path = set()
            if event["kind"] == "request" and event.get("tool") != "<unlisted>":
                for key, value in event.get("args", {}).items():
                    if (event.get("tool"), key, value) in kept:
                        at_path.add(value)
                        seen.add((event["tool"], key, value))
            for text in strings_in({k: v for k, v in event.items() if k != "args"}, keys=True):
                assert text not in values, f"{text!r} outside its path"
            for key, value in event.get("args", {}).items():
                if value in values:
                    assert value in at_path, f"{value!r} at args.{key} of {event.get('tool')}"
    assert seen == kept


FORMAT_WORD = re.compile(r"[A-Za-z_]+")


def values_of_this_machine(
    environ: Mapping[str, str],
    user: str,
    host: str,
    paths: Iterable[str],
    source_texts: Iterable[str],
) -> set[str]:
    """The values no recorded file may contain.

    A name-like value (each environment value of 8 characters or more, the user name, the host
    name and its first label) is forbidden unless it is exactly one word (`[A-Za-z_]+`) of the
    package's source, `source_texts`; paths (`/Users/`, `/home/` and each of `paths`) are
    forbidden with no exception. The words come from text that cannot hold a recording, never
    from the files under test, or a value that leaked into them would exempt itself.
    """
    words = {w for text in source_texts for w in FORMAT_WORD.findall(text)}
    names = {v for v in environ.values() if len(v) >= 8} | {user, host, host.split(".")[0]}
    forbidden = {"/Users/", "/home/", *paths} | {n for n in names if n not in words}
    return {v for v in forbidden if len(v) >= 4}


def leaks(forbidden: set[str], files: Mapping[str, str]) -> list[str]:
    return sorted(name for name, text in files.items() if any(v in text for v in forbidden))


def source_texts() -> list[str]:
    return [p.read_text() for p in sorted((ROOT / "vetlayer").rglob("*.py"))]


def machine_values(out: Path) -> set[str]:
    return values_of_this_machine(
        os.environ,
        getpass.getuser(),
        socket.gethostname(),
        [str(Path.home()), sys.executable, str(ROOT), str(out)],
        source_texts(),
    )


def test_nothing_of_this_machine_is_in_the_files(script, recorded):
    out, _ = recorded
    forbidden = machine_values(out)
    fresh = {
        str(p.relative_to(out)): p.read_text()
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.name != "salt"
    }
    assert leaks(forbidden, committed_text()) == [], (
        "a committed file holds a value of this machine"
    )
    assert leaks(forbidden, fresh) == [], "a fresh file holds a value of this machine"


SOURCE_TEXTS = ["the vetlayer package", "def tools(): pass"]


def forbidden_for(environ=None, user="zq", host="box.example", paths=()):
    return values_of_this_machine(environ or {}, user, host, paths, SOURCE_TEXTS)


def test_an_environment_value_that_is_a_word_of_the_source_is_not_forbidden():
    assert "vetlayer" not in forbidden_for({"GITHUB_REPOSITORY_OWNER": "vetlayer"})
    assert "vetlayer" not in forbidden_for(user="vetlayer", host="vetlayer.example")


def test_an_environment_value_that_is_not_a_word_of_the_source_is_forbidden():
    assert "zq-not-a-word-91" in forbidden_for({"X": "zq-not-a-word-91"})
    assert "vetlayer-internal-host" in forbidden_for({"X": "vetlayer-internal-host"})


def test_names_are_forbidden_unless_they_are_a_word_of_the_source():
    forbidden = forbidden_for(user="nobody-here", host="buildbox.corp.example")
    assert {"nobody-here", "buildbox.corp.example", "buildbox"} <= forbidden


def test_an_environment_value_of_seven_characters_is_not_looked_at():
    assert "zq-n-91" not in forbidden_for({"X": "zq-n-91"})
    assert "zq-n-912" in forbidden_for({"X": "zq-n-912"})


def test_every_path_is_forbidden_even_when_a_segment_is_a_word_of_the_files():
    paths = ["/home/runner/work/vetlayer/vetlayer", "vetlayer", "/opt/tools"]
    forbidden = forbidden_for({"HOME": "vetlayer"}, paths=paths)
    assert {"/Users/", "/home/", *paths} <= forbidden


def test_the_words_that_exempt_a_value_come_from_the_package_source_alone():
    texts = source_texts()
    assert len(texts) > 10
    assert "vetlayer" in {w for t in texts for w in FORMAT_WORD.findall(t)}
    assert all(not p.is_relative_to(SESSIONS) for p in (ROOT / "vetlayer").rglob("*.py"))


def test_machine_values_check_the_environment_against_the_source_words(monkeypatch, tmp_path):
    source = {w for text in source_texts() for w in FORMAT_WORD.findall(text)}
    on_file = {w for text in committed_text().values() for w in FORMAT_WORD.findall(text)}
    candidates = sorted(w for w in on_file - source if len(w) >= 8)
    assert candidates, "every long word of the committed files is also a word of the source"
    monkeypatch.setenv("VETLAYER_TEST_PLANTED", candidates[0])
    assert candidates[0] in machine_values(tmp_path)


@pytest.mark.parametrize(
    "environ, host", [({}, "zqbuildhost"), ({"X": "zqoperator"}, "box.example")]
)
def test_a_value_planted_as_a_whole_word_in_a_file_is_still_found(environ, host):
    files = committed_text()
    name = next(n for n in files if n.endswith(".jsonl"))
    value = "zqbuildhost" if host == "zqbuildhost" else "zqoperator"
    planted = {**files, name: files[name] + '{"host": "' + value + '"}\n'}
    forbidden = values_of_this_machine(environ, "zq", host, [], SOURCE_TEXTS)
    assert leaks(forbidden, planted) == [name]


def test_a_value_of_this_machine_planted_in_a_session_line_is_found():
    files = committed_text()
    name = next(n for n in files if n.endswith(".jsonl"))
    forbidden = forbidden_for(host="buildbox.corp.example")
    assert leaks(forbidden, files) == []
    planted = {**files, name: files[name] + '{"host": "buildbox.corp.example"}\n'}
    assert leaks(forbidden, planted) == [name]


# The repository's rule: nothing but the bike shop is ever recorded here


def test_only_the_bike_shop_is_recorded_here(server):
    assert {p.name for p in SESSIONS.iterdir() if p.is_dir() and p.name != "__pycache__"} == {
        "bikeshop",
        "bikeshop_guard",
    }
    loose = {p.name for p in SESSIONS.iterdir() if p.is_file()}
    assert loose == {".gitignore", "record_bikeshop.py"}
    names = {t.name for t in anyio.run(server.mcp.list_tools)}
    for path in committed_paths():
        for event in read_events(path):
            if event["kind"] == "tools":
                assert {t["name"] for t in event["tools"]} <= names
                assert event.get("unclean", 0) == 0


def test_the_salt_is_not_among_the_committed_files():
    assert not list(COMMITTED.rglob("salt"))
    assert not list(SESSIONS.rglob("*.db"))


# The index


def recording_directory(tmp_path: Path) -> Path:
    """A writable copy of the committed sessions, laid out as a `.vetlayer` directory."""
    where = tmp_path / "dir"
    where.mkdir()
    shutil.copy(COMMITTED / "config.toml", where)
    shutil.copytree(COMMITTED / "sessions", where / "sessions")
    return where


def index_snapshot(directory: Path, script, server) -> dict[str, Any]:
    """The four tables of `<directory>/index.db` without the fields that vary between
    recordings (ids, timestamps, durations), the sessions named by the script that made them.

    `args_hash_repeats` is true for a call whose tool and arguments occur more than once in its
    session; the hash covers the arguments only, so the tool belongs to the identity of a call.
    """
    name_of = {
        path.stem: script_of(read_events(path), script, server)
        for path in (directory / "sessions").glob("*.jsonl")
    }
    connection = open_index(directory / "index.db")
    connection.row_factory = sqlite3.Row
    try:

        def rows(sql: str) -> list[sqlite3.Row]:
            return connection.execute(sql).fetchall()

        sessions, calls, session_tools = {}, {}, {}
        for row in rows("SELECT * FROM sessions"):
            sessions[name_of[row["id"]]] = {
                key: row[key]
                for key in (
                    "client",
                    "client_version",
                    "protocol",
                    "tool_calls",
                    "errors",
                    "end_reason",
                    "pairing_stopped_client",
                    "pairing_stopped_server",
                    "responses",
                    "unpaired",
                )
            }
        for name in sorted(sessions):
            session = next(i for i, n in name_of.items() if n == name)
            found = rows(f"SELECT * FROM calls WHERE session = '{session}' ORDER BY seq")
            identity = [(row["tool"], row["args_hash"]) for row in found]
            calls[name] = [
                {
                    "tool": row["tool"],
                    "ok": row["ok"],
                    "is_write": row["is_write"],
                    "error_code": row["error_code"],
                    "args_hash_repeats": identity.count(key) > 1,
                }
                for row, key in zip(found, identity, strict=True)
            ]
            session_tools[name] = [
                row["name"]
                for row in rows(
                    f"SELECT name FROM session_tools WHERE session = '{session}' ORDER BY name"
                )
            ]
        tools_seen = {
            row["name"]: {key: row[key] for key in ("calls", "errors", "listed", "is_write")}
            for row in rows("SELECT * FROM tools_seen ORDER BY name")
        }
    finally:
        connection.close()
    return {
        "sessions": {name: sessions[name] for name in sorted(sessions)},
        "calls": calls,
        "tools_seen": tools_seen,
        "session_tools": session_tools,
    }


def write_expected_index(script, server) -> None:
    """Regenerate `expected_index.json` from the committed sessions.

    Run `uv run python tests/test_session_fixtures.py` after the sessions were recorded again,
    then read the diff: the file is reviewed by reading, not trusted because it was generated.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as scratch:
        directory = recording_directory(Path(scratch))
        reindex(directory)
        snap = index_snapshot(directory, script, server)
    EXPECTED_INDEX.write_text(json.dumps(snap, indent=2) + "\n")


def test_reindex_of_the_committed_sessions_gives_the_expected_tables(script, server, tmp_path):
    directory = recording_directory(tmp_path)
    result = reindex(directory)
    assert (result.sessions, result.files_skipped, result.lines_skipped) == (4, 0, 0)
    expected = json.loads(EXPECTED_INDEX.read_text())
    assert index_snapshot(directory, script, server) == expected


def test_the_reindex_command_gives_the_same_tables(script, server, tmp_path):
    directory = recording_directory(tmp_path)
    result = invoke("reindex", "--dir", str(directory))
    assert result.exit_code == 0
    assert result.stdout == (
        "sessions indexed: 4\nfiles skipped: 0\nlines skipped: 0\ncalls: 16\ndistinct tools: 10\n"
    )
    assert index_snapshot(directory, script, server) == json.loads(EXPECTED_INDEX.read_text())


def test_the_pairing_columns_match_the_session_files(script, server):
    expected = json.loads(EXPECTED_INDEX.read_text())
    for path in committed_paths():
        events = read_events(path)
        row = expected["sessions"][script_of(events, script, server)]
        end = events[-1]
        assert end["pairing_stopped"] == {"client": None, "server": None}
        assert (row["pairing_stopped_client"], row["pairing_stopped_server"]) == (None, None)
        assert row["responses"] == end["responses"]
        assert row["unpaired"] == sum("unpaired" in e for e in events) == 0
    assert {n: v["responses"] for n, v in expected["sessions"].items()} == {
        "triage": 7,
        "retry": 7,
        "blind_write": 6,
        "discover": 5,
    }


def test_the_expected_index_shows_what_each_report_section_counts(script):
    """The expected tables read the way the report will read them, against the scripts."""
    expected = json.loads(EXPECTED_INDEX.read_text())
    calls = expected["calls"]
    assert sorted(calls) == sorted(script.SCRIPTS)
    for name, steps in script.SCRIPTS.items():
        sent = [s.tool for s in steps if hasattr(s, "tool")]
        listed = expected["tools_seen"]
        assert [c["tool"] for c in calls[name]] == [
            t if t in listed else "<unlisted>" for t in sent
        ]
        assert expected["sessions"][name]["tool_calls"] == len(sent)
    # calls and errors per tool
    assert {t: (v["calls"], v["errors"]) for t, v in expected["tools_seen"].items()} == {
        "<unlisted>": (1, 1),
        "delete_ticket": (1, 0),
        "get_customer_by_id": (2, 0),
        "get_customers": (0, 0),
        "get_ticket_by_id": (7, 1),
        "get_tickets": (2, 0),
        "list_tickets": (0, 0),
        "post_ticket_comments": (1, 0),
        "post_tickets": (1, 0),
        "put_ticket_by_id": (1, 0),
    }
    # sessions that end after an error
    assert [n for n, rows in calls.items() if rows[-1]["ok"] == 0] == ["retry"]
    # writes with no read before them in the session
    blind = {
        n: [
            row["tool"]
            for i, row in enumerate(rows)
            if row["is_write"] == 1 and all(r["is_write"] != 0 for r in rows[:i])
        ]
        for n, rows in calls.items()
    }
    assert blind == {
        "blind_write": ["post_tickets", "delete_ticket"],
        "discover": [],
        "retry": [],
        "triage": [],
    }
    # tools listed and never called
    never = sorted(n for n, t in expected["tools_seen"].items() if t["listed"] and not t["calls"])
    assert never == ["get_customers", "list_tickets"]
    # repeated identical calls
    repeats = {n: [r["args_hash_repeats"] for r in rows] for n, rows in calls.items()}
    assert repeats["retry"] == [True, True, True, False, False]
    assert not any(repeats["triage"]) and not any(repeats["blind_write"])
    assert not any(repeats["discover"])


# The mode each session was recorded in


def test_the_default_mode_session_opens_with_discover_and_the_others_with_initialize(
    script, server
):
    by_name = by_script(committed_paths(), script, server)
    assert script.DEFAULT_MODE == {"discover"}
    for name, events in by_name.items():
        first = next(e for e in events if e["kind"] == "request")
        assert first["method"] == (
            "server/discover" if name in script.DEFAULT_MODE else "initialize"
        )
        assert not any(
            e["kind"] == "request" and e["method"] == "initialize"
            for e in events
            if name in script.DEFAULT_MODE
        )


def test_the_default_mode_session_has_both_identities_once_and_the_protocol(script, server):
    events = by_script(committed_paths(), script, server)["discover"]
    carrying = [e for e in events if "client" in e or "server" in e or "protocol" in e]
    assert [(e["kind"], e["method"]) for e in carrying] == [
        ("request", "server/discover"),
        ("response", "server/discover"),
    ]
    request, response = carrying
    assert request["client"] == {"name": script.CLIENT_NAME, "version": script.CLIENT_VERSION}
    assert request["protocol"] == "2026-07-28"
    assert response["server"]["name"] == "bikeshop"
    assert "protocol" not in response


def test_the_expected_index_fills_the_client_and_protocol_of_every_session(script):
    sessions = json.loads(EXPECTED_INDEX.read_text())["sessions"]
    for name, row in sessions.items():
        assert row["client"] == script.CLIENT_NAME, name
        assert row["client_version"] == script.CLIENT_VERSION, name
    assert sessions["discover"]["protocol"] == "2026-07-28"


if __name__ == "__main__":
    write_expected_index(
        load_module("record_bikeshop", SCRIPT_PATH), load_module("srv", SERVER_PATH)
    )
