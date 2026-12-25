"""The recorded bike-shop sessions with the guard on, in
`tests/fixtures/sessions/bikeshop_guard/`: what the recording, the index and the report say
about the guard, through the real proxy.

The committed files are never written to here: the tests that need a writable directory copy
them first.

`bikeshop_guard_sessions.txt` is the stdout of `uv run vetlayer report --dir COPY` for a copy
of the committed sessions; `bikeshop_guard_sessions.json` is the same with `--json` and the
copy's `sessions` path replaced by `"<directory>"`. Write them again with those commands,
never by hand.
"""

import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import anyio
import pytest
from index_sessions import table
from test_cli import invoke
from test_report_cli import numbers
from test_session_fixtures import (
    SCRIPT_PATH,
    SERVER_PATH,
    SESSIONS,
    load_module,
    normalised,
    read_events,
)

from vetlayer.index import reindex

COMMITTED = SESSIONS / "bikeshop_guard"
GOLDEN = SESSIONS.parent / "report"
GUARDED_NAMES = ["delete_ticket", "post_tickets", "put_ticket_by_id"]
# A token is 32 random bytes in the URL-safe alphabet: 43 characters.
TOKEN_SHAPE = re.compile(rb"[A-Za-z0-9_-]{43}")
# The session files that were committed before the guarded ones, by the SHA-256 of their bytes.
EARLIER = {
    "s_01MAN8VW4PQJVZKGGGKTP36QJB": (
        "cc698c4443a9756ef9fa00e503be5c23dc4191bc6d76d85f6df1479732958641"
    ),
    "s_01MAN8VXKWRGJ7C4RC64WA7VMV": (
        "09708d3269a3c733e971c0cf224210a17af66aea38782f9e1779ff17bd48b3d4"
    ),
    "s_01MAN8VYZSKQY31KFCT7YTEKMX": (
        "ac78d1bf01c1ed7a7de87c3bc21d0d10e737ddbc1417458e294e4955b39240ad"
    ),
    "s_01MANPJPWACMP7WQPNAHMBQX3N": (
        "e24d5f895cefce0c169f65b967dfd6a4b649c8a788a0c263162e593aa43ba86e"
    ),
}
ANSWER = ("response", "proxy")
EXPECTED = {
    "confirmed": [
        ("request", "client", "get_ticket_by_id"),
        ("response", "server"),
        ("request", "client", "delete_ticket", "held"),
        ANSWER,
        ("request", "client", "delete_ticket", "confirmed"),
        ("response", "server"),
    ],
    "abandoned": [
        ("request", "client", "post_tickets", "held"),
        ANSWER,
        ("request", "client", "get_tickets"),
        ("response", "server"),
    ],
    "refused": [
        ("request", "client", "delete_ticket", "held"),
        ANSWER,
        ("request", "client", "delete_ticket", "confirmed"),
        ("response", "server"),
        ("request", "client", "delete_ticket", "refused", "used"),
        ANSWER,
        ("request", "client", "delete_ticket", "held"),
        ANSWER,
        ("request", "client", "delete_ticket", "refused", "other_arguments"),
        ANSWER,
        ("request", "client", "delete_ticket", "refused", "unknown_token"),
        ANSWER,
        ("request", "client", "post_ticket_comments"),
        ("response", "server"),
    ],
}


@pytest.fixture(scope="module")
def script():
    return load_module("record_bikeshop_guarded", SCRIPT_PATH)


@pytest.fixture(scope="module")
def recorded(script, tmp_path_factory):
    out = tmp_path_factory.mktemp("guarded") / "dir"
    return out, script.record_guarded(out)


@pytest.fixture
def copy(tmp_path):
    target = tmp_path / "bikeshop_guard"
    shutil.copytree(COMMITTED, target)
    return target


def committed_paths() -> list[Path]:
    return sorted((COMMITTED / "sessions").glob("*.jsonl"))


def said(event: dict) -> tuple:
    """What an event of a call says: who sent it, the tool of a request, the guard's words."""
    tool = event.get("tool") if event["kind"] == "request" else None
    words = [event["kind"], event.get("from"), tool, event.get("guard"), event.get("cause")]
    return tuple(word for word in words if word is not None)


def calls_of(events: list[dict]) -> list[tuple]:
    kinds = [event["kind"] for event in events]
    return [said(event) for event in events[kinds.index("tools") + 1 : -1]]


def by_script(paths: list[Path]) -> dict[str, list[dict]]:
    found = {}
    for path in paths:
        events = read_events(path)
        (name,) = [name for name, calls in EXPECTED.items() if calls == calls_of(events)]
        found[name] = events
    return found


# Refusals first: what must not be in a committed file


def with_the_shape_of_a_token(folder: Path) -> tuple[int, list[str]]:
    """How many files under `folder` were looked at, scripts and `__pycache__` left out, and the
    names of those that hold anything of the shape of a token."""
    files = [
        path
        for path in folder.rglob("*")
        if path.is_file()
        and path.suffix != ".py"
        and "__pycache__" not in path.relative_to(folder).parts
    ]
    return len(files), [path.name for path in files if TOKEN_SHAPE.search(path.read_bytes())]


def test_what_python_leaves_beside_a_script_is_not_taken_for_a_session_file(tmp_path):
    """Compiled code holds the path of the checkout, which can have the shape of a token."""
    folder = tmp_path / "__pycache__" / "sessions"  # a checkout may stand anywhere
    (folder / "bikeshop" / "__pycache__").mkdir(parents=True)
    (folder / "bikeshop" / "__pycache__" / "script.pyc").write_bytes(b"x" * 43)
    (folder / "bikeshop" / "s_1.jsonl").write_bytes(b"x" * 43)
    (folder / "bikeshop" / "s_2.jsonl").write_bytes(b"x" * 42)
    assert with_the_shape_of_a_token(folder) == (2, ["s_1.jsonl"])


def test_no_committed_session_file_holds_anything_of_the_shape_of_a_token():
    looked_at, found = with_the_shape_of_a_token(SESSIONS)
    assert looked_at >= 11 and found == []


def test_the_shape_finds_a_token_the_guard_makes():
    import secrets

    token = secrets.token_urlsafe(32)
    assert len(token) == 43 and TOKEN_SHAPE.fullmatch(token.encode())


def test_the_guarded_files_never_name_the_token_parameter_or_the_proposal(script):
    for path in committed_paths():
        data = path.read_bytes()
        assert script.TOKEN_PARAM.encode() not in data
        assert b"Confirmation" not in data and b"VetLayer is holding" not in data


def test_the_script_writes_no_token_to_its_output(script, tmp_path, capfd):
    assert script.main(["--guard", str(tmp_path / "out")]) == 0
    printed = capfd.readouterr()
    assert TOKEN_SHAPE.search((printed.out + printed.err).encode()) is None
    assert sorted(line.split(":")[0] for line in printed.out.splitlines()) == sorted(EXPECTED)
    for path in (tmp_path / "out").rglob("*"):
        if path.is_file() and path.name != "salt":
            assert TOKEN_SHAPE.search(path.read_bytes()) is None, path.name


def test_the_script_refuses_any_other_first_argument(script, tmp_path):
    for argv in (["--guarded", str(tmp_path)], ["--guard", "a", "b"], [str(tmp_path), "--guard"]):
        with pytest.raises(SystemExit) as refused:
            script.main(argv)
        assert refused.value.code == 2


def test_the_session_files_committed_earlier_have_the_bytes_they_had():
    found = {
        path.stem: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (SESSIONS / "bikeshop" / "sessions").glob("*.jsonl")
    }
    assert found == EARLIER


# The recording


def test_only_the_bike_shop_is_recorded_and_no_salt_or_index_is_committed():
    server = load_module("bikeshop_server_for_guard_fixture_tests", SERVER_PATH)
    names = {tool.name for tool in anyio.run(server.mcp.list_tools)}
    for path in committed_paths():
        for event in read_events(path):
            if event["kind"] == "tools":
                assert {tool["name"] for tool in event["tools"]} == names
                assert event.get("unclean", 0) == 0
    assert not list(COMMITTED.rglob("salt")) and not list(COMMITTED.rglob("*.db"))


def test_the_committed_folder_holds_a_config_three_sessions_and_a_readme(script):
    assert sorted(path.name for path in COMMITTED.iterdir()) == [
        "README.md",
        "config.toml",
        "sessions",
    ]
    assert len(committed_paths()) == 3
    assert (COMMITTED / "config.toml").read_text() == script.GUARD_CONFIG


def test_a_new_recording_equals_the_committed_one_but_for_the_varying_fields(recorded):
    _, files = recorded
    fresh = by_script(sorted(files.values()))
    committed = by_script(committed_paths())
    assert sorted(fresh) == sorted(committed) == sorted(EXPECTED)
    for name in EXPECTED:
        assert normalised(fresh[name]) == normalised(committed[name]), name


@pytest.mark.parametrize("path", committed_paths(), ids=lambda p: "session")
def test_each_file_is_one_whole_paired_session_recorded_with_the_guard_on(path):
    events = read_events(path)
    assert events[0]["kind"] == "session_start" and events[0]["guard"] is True
    assert [event["kind"] for event in events].count("guard") == 1
    assert events[1]["kind"] == "guard" and events[1]["tools"] == GUARDED_NAMES
    end = events[-1]
    assert end["kind"] == "session_end" and end["reason"] == "close"
    assert end["dropped"] == 0 and end["lost"] == {"client": 0, "server": 0}
    assert end["pairing_stopped"] == {"client": None, "server": None}
    assert all("unpaired" not in event for event in events)
    for request, response in zip(events, events[1:], strict=False):
        if request.get("guard") in ("held", "refused"):
            assert response["kind"] == "response" and response["from"] == "proxy"
            assert response["id"] == request["id"] and response["ok"] is False
            assert response["tool"] == request["tool"]
            assert [block["type"] for block in response["content"]] == ["text"]
        elif response.get("from") == "proxy":
            pytest.fail("an answer of the proxy follows a line the guard did not answer")


def test_a_confirming_call_has_the_hash_of_the_call_it_confirms_and_one_redacted_key():
    events = by_script(committed_paths())["confirmed"]
    held, confirmed = [event for event in events if event["kind"] == "request" and "guard" in event]
    assert held["args_hash"] == confirmed["args_hash"]
    assert held["args"] == {"ticket_id": "<redacted:number>"}
    assert confirmed["args"] == {"ticket_id": "<redacted:number>", "<redacted:key>": 1}


# The index and the report over them


def test_the_index_of_the_committed_sessions(copy):
    reindex(copy)
    assert [row["guard"] for row in table(copy / "index.db", "sessions")] == [1, 1, 1]
    calls = Counter(
        (row["tool"], row["guard"], row["guard_cause"], row["ok"])
        for row in table(copy / "index.db", "calls")
    )
    assert calls == {
        ("get_ticket_by_id", None, None, 1): 1,
        ("get_tickets", None, None, 1): 1,
        ("post_ticket_comments", None, None, 1): 1,
        ("delete_ticket", "held", None, 0): 3,
        ("delete_ticket", "confirmed", None, 1): 2,
        ("delete_ticket", "refused", "used", 0): 1,
        ("delete_ticket", "refused", "other_arguments", 0): 1,
        ("delete_ticket", "refused", "unknown_token", 0): 1,
        ("post_tickets", "held", None, 0): 1,
    }
    assert table(copy / "index.db", "guard_other") == []
    names = Counter(row["name"] for row in table(copy / "index.db", "guarded_tools"))
    assert names == dict.fromkeys(GUARDED_NAMES, 3)
    assert [row["tool_lists"] for row in table(copy / "index.db", "sessions")] == [1, 1, 1]


def test_the_text_report_of_the_guarded_sessions_matches_its_golden(copy):
    result = invoke("report", "--dir", str(copy))
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (GOLDEN / "bikeshop_guard_sessions.txt").read_text()


def test_the_json_report_of_the_guarded_sessions_matches_its_golden(copy):
    result = invoke("report", "--dir", str(copy), "--json")
    assert result.exit_code == 0 and result.stderr == ""
    folder = json.dumps(str((copy / "sessions").resolve()))
    assert (
        result.stdout.replace(folder, '"<directory>"')
        == (GOLDEN / "bikeshop_guard_sessions.json").read_text()
    )


def test_every_number_in_the_text_is_in_the_json_and_the_other_way_round(copy):
    text = invoke("report", "--dir", str(copy)).stdout
    data = json.loads(invoke("report", "--dir", str(copy), "--json").stdout)
    del data["pairing"]["stopped"]
    text = re.sub(r"^[0-9]\. ", "", text, flags=re.M)
    text = re.sub(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+Z", "", text)
    printed = Counter(re.findall(r"[0-9]+(?:\.[0-9]%|)", text))
    expected = Counter(numbers(data)) + Counter([str(len(data["never_called"]["tools"]))])
    # The text prints the sessions once more, beside the guarded ones; the counts of held calls
    # without a hash, of sessions without a tool list and of further guarded tools are each
    # printed only when there is one.
    expected += Counter([str(data["totals"]["sessions"])])
    names = data["guard"]["guarded_not_listed"]
    unprinted = [names["sessions_without_tool_list"], names["more_tools"]]
    unprinted.append(data["guard"]["never_confirmed"]["without_hash"])
    assert unprinted == [0, 0, 0]
    expected -= Counter(map(str, unprinted))
    assert printed == expected


def test_the_report_of_the_guarded_sessions_says_what_was_held_confirmed_and_refused(copy):
    data = json.loads(invoke("report", "--dir", str(copy), "--json").stdout)
    assert data["totals"]["tool_calls"] == 5 and data["totals"]["calls_answered_by_guard"] == 7
    assert data["totals"]["errors"] == 0
    found = data["guard"]
    assert (found["sessions"], found["held"], found["confirmed"], found["refused"]) == (3, 4, 2, 3)
    assert found["never_confirmed"]["never_confirmed"] == 2
    assert found["writes_not_guarded"] == {
        "guard_on": [{"tool": "post_ticket_comments", "calls": 1}],
        "guard_off": [],
    }
    assert found["guarded_not_listed"] == {
        "sessions": 3,
        "sessions_without_tool_list": 0,
        "tools": [],
        "more_tools": 0,
    }
    assert data["repeated_calls"] == []
