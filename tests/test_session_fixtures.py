"""The recorded bike-shop sessions in `tests/fixtures/sessions/bikeshop/`: the regression suite
for the session recorder, the index and (next) the report.

The committed files are never written to here: tests that need a writable directory copy them
first, and a guard at the end of the module fails if anything under `tests/fixtures/sessions/`
changed while it ran.
"""

import hashlib
import importlib.util
import json
import os
import socket
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest

from vetlayer.record import Allowlist

ROOT = Path(__file__).resolve().parent.parent
SESSIONS = ROOT / "tests" / "fixtures" / "sessions"
COMMITTED = SESSIONS / "bikeshop"
SERVER_PATH = ROOT / "examples" / "bikeshop" / "server.py"
SCRIPT_PATH = SESSIONS / "record_bikeshop.py"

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


def test_the_script_records_config_salt_and_three_sessions(recorded, script):
    out, files = recorded
    assert sorted(files) == ["blind_write", "retry", "triage"]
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


def test_the_committed_config_is_the_one_the_script_writes(recorded):
    out, _ = recorded
    assert (COMMITTED / "config.toml").read_bytes() == (out / "config.toml").read_bytes()


def test_the_committed_folder_holds_what_a_recording_directory_holds_and_a_readme():
    assert sorted(p.name for p in COMMITTED.iterdir()) == [
        "README.md",
        "config.toml",
        "sessions",
    ]
    assert len(committed_paths()) == 3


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
        start = next(e for e in read_events(path) if e.get("method") == "initialize")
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


def test_nothing_of_this_machine_is_in_the_files(script, recorded):
    out, _ = recorded
    host = socket.gethostname()
    forbidden = {
        "/Users/",
        "/home/",
        str(Path.home()),
        sys.executable,
        str(ROOT),
        str(out),
        host,
        host.split(".")[0],
    }
    forbidden |= {v for v in os.environ.values() if len(v) >= 8}
    forbidden = {v for v in forbidden if len(v) >= 4}
    fresh = {
        str(p.relative_to(out)): p.read_text()
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.name != "salt"
    }
    for where, files in (("committed", committed_text()), ("fresh", fresh)):
        for name, text in files.items():
            for value in forbidden:
                assert value not in text, f"{where} {name} holds a value of this machine"


def test_the_salt_is_not_among_the_committed_files():
    assert not list(COMMITTED.rglob("salt"))
    assert not list(SESSIONS.rglob("*.db"))
