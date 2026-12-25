"""Session files are untrusted input: reindex indexes what it can and never raises."""

import io
import json
import os
from pathlib import Path

import pytest
from index_sessions import FIRST_LIST, OK, initialize, table
from recording import Session, tool

import vetlayer.index as index_module
from vetlayer.index import reindex

PLANTED = "plantedmark4471"


def recorded(directory: Path) -> tuple[str, list[dict]]:
    """A real session (one listed tool, one successful call), as its session id and events."""
    session = Session(directory)
    initialize(session)
    session.list_tools(FIRST_LIST)
    call = session.call("search_tickets", {"status": "open"})
    session.result(call, OK)
    session.close()
    return session.recorder.session_id, session.events()


def write(path: Path, events: list) -> None:
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def sessions_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "sessions"
    directory.mkdir(exist_ok=True)
    return directory


def good(tmp_path: Path) -> str:
    """A valid session in `tmp_path`; the others of a test are planted beside it."""
    return recorded(tmp_path)[0]


def plant(tmp_path: Path, name: str, content: bytes | list) -> Path:
    path = sessions_dir(tmp_path) / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        write(path, content)
    return path


def planted_copy(tmp_path: Path, edit) -> tuple[str, list[dict]]:
    """A fresh recorded session whose events `edit` changes, written under its own name."""
    scratch = tmp_path / "scratch"
    session_id, events = recorded(scratch)
    events = edit(events) or events
    (scratch / "sessions" / f"{session_id}.jsonl").unlink()
    plant(tmp_path, f"{session_id}.jsonl", events)
    return session_id, events


def of_kind(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["kind"] == kind]


def test_an_empty_file_is_skipped_and_the_others_stay(tmp_path):
    keep = good(tmp_path)
    plant(tmp_path, "s_empty.jsonl", b"")
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert [row["id"] for row in table(tmp_path / "index.db", "sessions")] == [keep]


def test_a_torn_last_line_is_one_skipped_line(tmp_path):
    session_id, events = recorded(tmp_path / "scratch")
    raw = (tmp_path / "scratch" / "sessions" / f"{session_id}.jsonl").read_bytes()
    plant(tmp_path, f"{session_id}.jsonl", raw[:-30])
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped, result.lines_skipped) == (1, 0, 1)
    [row] = table(tmp_path / "index.db", "sessions")
    assert row["ended"] is None and row["tool_calls"] == 1


def test_binary_garbage_is_skipped(tmp_path):
    keep = good(tmp_path)
    plant(tmp_path, "s_garbage.jsonl", bytes(range(256)) * 400)
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert table(tmp_path / "index.db", "sessions")[0]["id"] == keep


def test_garbage_lines_in_a_good_file_are_counted(tmp_path):
    session_id, events = recorded(tmp_path / "scratch")
    lines = [json.dumps(event) for event in events]
    lines[2:2] = [f"{PLANTED} not json", "\xff\xfe".encode("latin-1").decode("utf-8", "replace")]
    plant(tmp_path, f"{session_id}.jsonl", ("\n".join(lines) + "\n").encode("utf-8") + b"\xff\n")
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped) == (1, 3)


def test_blank_lines_are_not_counted(tmp_path):
    session_id, events = recorded(tmp_path / "scratch")
    lines = [json.dumps(event) for event in events]
    plant(tmp_path, f"{session_id}.jsonl", ("\n\n".join(lines) + "\n\n").encode())
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped) == (1, 0)


def test_a_five_megabyte_line_is_skipped_and_the_rest_is_read(tmp_path):
    session_id, events = recorded(tmp_path / "scratch")
    lines = [json.dumps(event).encode() for event in events]
    lines.insert(3, b'{"kind":"other","pad":"' + b"x" * (5 * 1024 * 1024) + b'"}')
    plant(tmp_path, f"{session_id}.jsonl", b"\n".join(lines) + b"\n")
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped, result.calls) == (1, 1, 1)


def test_a_long_line_is_never_read_past_the_cap(tmp_path):
    limits: list[int] = []

    class Spy(io.BytesIO):
        def readline(self, size=-1):
            limits.append(size)
            return super().readline(size)

    cap = index_module.MAX_LINE_BYTES
    exact = b"x" * (cap - 1) + b"\n"
    data = b"a\n" + b"y" * (3 * cap) + b"\n" + exact + b"z" * (cap + 1)
    got = list(index_module._lines(Spy(data)))
    assert got == [b"a\n", None, exact, None]
    assert limits and all(0 < size <= cap + 1 for size in limits)


def test_a_json_array_per_line_is_skipped(tmp_path):
    session_id, events = recorded(tmp_path / "scratch")
    lines = [json.dumps(event) for event in events]
    lines[2:2] = ["[1, 2, 3]", '"text"', "7", "null"]
    plant(tmp_path, f"{session_id}.jsonl", ("\n".join(lines) + "\n").encode())
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped) == (1, 4)


def test_a_file_of_arrays_is_skipped(tmp_path):
    plant(tmp_path, "s_arrays.jsonl", b"[1]\n[2]\n")
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (0, 1)


def test_deep_nesting_is_a_skipped_line(tmp_path):
    session_id, events = recorded(tmp_path / "scratch")
    lines = [json.dumps(event).encode() for event in events]
    lines.insert(2, b"[" * 200_000 + b"]" * 200_000)
    plant(tmp_path, f"{session_id}.jsonl", b"\n".join(lines) + b"\n")
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped) == (1, 1)


def test_events_of_unknown_kinds_are_skipped(tmp_path):
    def edit(events):
        own = events[0]["session"]
        events[2:2] = [
            {"session": own, "kind": "from_the_future"},
            {"session": own, "kind": 7},
            {"session": own, "no_kind": True},
        ]

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped, result.calls) == (1, 3, 1)


def test_the_kinds_the_index_ignores_are_not_skipped(tmp_path):
    def edit(events):
        own = events[0]["session"]
        events[2:2] = [
            {"session": own, "kind": "notification", "from": "client", "method": "ping"},
            {"session": own, "kind": "other", "from": "client"},
            {"session": own, "kind": "truncated"},
        ]

    planted_copy(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 0


@pytest.mark.parametrize("version", [2, 0, "1", True, 1.0, None, [1]])
def test_another_format_version_skips_the_file(tmp_path, version):
    keep = good(tmp_path)

    def edit(events):
        events[0]["v"] = version

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert [row["id"] for row in table(tmp_path / "index.db", "sessions")] == [keep]


def test_a_file_that_starts_with_another_event_is_skipped(tmp_path):
    def edit(events):
        events.insert(0, events.pop(2))

    planted_copy(tmp_path, edit)
    assert (reindex(tmp_path).sessions, reindex(tmp_path).files_skipped) == (0, 1)


def test_a_renamed_file_is_not_trusted(tmp_path):
    keep = good(tmp_path)
    _, events = recorded(tmp_path / "scratch")
    plant(tmp_path, "s_other_name.jsonl", events)
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert table(tmp_path / "index.db", "sessions")[0]["id"] == keep


def test_an_event_of_another_session_is_skipped(tmp_path):
    def edit(events):
        events[3]["session"] = "s_someone_else"

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.sessions, result.lines_skipped) == (1, 1)


def test_a_second_session_start_is_skipped(tmp_path):
    def edit(events):
        events.insert(2, dict(events[0], seq=99))

    planted_copy(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1


def test_a_duplicate_seq_is_one_call(tmp_path):
    def edit(events):
        request = of_kind(events, "request")[-1]
        events.insert(events.index(request) + 1, dict(request, args_hash="ffffffffffffffff"))

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.calls, result.lines_skipped) == (1, 1)
    [row] = table(tmp_path / "index.db", "calls")
    assert row["args_hash"] != "ffffffffffffffff"


@pytest.mark.parametrize("change", ["missing", "null", "number", "long", "nul", "surrogate"])
def test_a_call_without_a_usable_tool_is_skipped(tmp_path, change):
    def edit(events):
        request = of_kind(events, "request")[-1]
        value = {
            "null": None,
            "number": 7,
            "long": "t" * 10_000,
            "nul": "a\x00b",
            "surrogate": "a\ud800b",
        }
        if change == "missing":
            del request["tool"]
        else:
            request["tool"] = value[change]

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.sessions, result.calls, result.lines_skipped) == (1, 0, 1)


@pytest.mark.parametrize("seq", ["4", None, 1.5, True, -1, 2**70, [4]])
def test_a_call_without_a_usable_seq_is_skipped(tmp_path, seq):
    def edit(events):
        of_kind(events, "request")[-1]["seq"] = seq

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.calls, result.lines_skipped) == (0, 1)


def response_of(events):
    return of_kind(events, "response")[-1]


@pytest.mark.parametrize("value", ["12", 1.5, None, [1], True, -3, 2**70])
def test_ms_and_bytes_take_only_a_plain_count(tmp_path, value):
    def edit(events):
        response_of(events)["ms"] = value
        response_of(events)["bytes"] = value

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [row] = table(tmp_path / "index.db", "calls")
    assert (row["ms"], row["bytes"]) == (None, None) and row["ok"] == 1


@pytest.mark.parametrize("value", ["1", "true", 1, None, [True]])
def test_ok_takes_only_a_boolean(tmp_path, value):
    def edit(events):
        response_of(events)["ok"] = value

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [row] = table(tmp_path / "index.db", "calls")
    assert row["ok"] is None and row["ms"] is not None
    assert table(tmp_path / "index.db", "sessions")[0]["errors"] == 0


@pytest.mark.parametrize("code", ["-32000", -32000.0, 1.5, 10**30, -(2**70), True, None, [1]])
def test_an_error_code_takes_only_an_integer_within_range(tmp_path, code):
    def edit(events):
        response_of(events).update(ok=False, error={"code": code, "message": "m"})

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [row] = table(tmp_path / "index.db", "calls")
    assert row["ok"] == 0 and row["error_code"] is None


def test_an_error_that_is_not_an_object_has_no_code(tmp_path):
    def edit(events):
        response_of(events).update(ok=False, error="text")

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "calls")[0]["error_code"] is None


def test_a_name_with_sql_in_it_is_data(tmp_path):
    nasty = "x'); DROP TABLE calls; --"

    def edit(events):
        of_kind(events, "request")[-1]["tool"] = nasty
        response_of(events)["tool"] = nasty
        of_kind(events, "tools")[0]["tools"].append({"name": nasty, "class": "write"})

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert result.lines_skipped == 0
    [row] = table(tmp_path / "index.db", "calls")
    assert row["tool"] == nasty and row["ok"] == 1
    names = [r["name"] for r in table(tmp_path / "index.db", "tools_seen")]
    assert nasty in names
    assert len(table(tmp_path / "index.db", "sessions")) == 1


def test_a_listed_name_that_cannot_be_stored_is_ignored(tmp_path):
    def edit(events):
        entries = of_kind(events, "tools")[0]["tools"]
        entries += [
            {"name": "n" * 10_000, "class": "read"},
            {"name": "a\x00b", "class": "read"},
            {"name": "a\ud800b", "class": "read"},
            {"name": 5, "class": "read"},
            {"class": "read"},
            "text",
            None,
        ]

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert result.tools == len(FIRST_LIST)


@pytest.mark.parametrize("tools", ["<redacted:array:6>", None, 5, {"a": 1}])
def test_a_tools_event_without_a_list_lists_nothing(tmp_path, tools):
    def edit(events):
        of_kind(events, "tools")[0]["tools"] = tools

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [row] = table(tmp_path / "index.db", "tools_seen")
    assert (row["name"], row["listed"]) == ("search_tickets", 0)


def test_a_tools_event_without_its_field_is_skipped(tmp_path):
    def edit(events):
        del of_kind(events, "tools")[0]["tools"]

    planted_copy(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1


@pytest.mark.parametrize("reason", ["crash", 5, None, "close\n"])
def test_an_end_reason_must_be_one_the_recorder_writes(tmp_path, reason):
    def edit(events):
        events[-1]["reason"] = reason

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [row] = table(tmp_path / "index.db", "sessions")
    assert row["end_reason"] is None and row["ended"] is not None


def test_the_end_reasons_are_the_recorders(tmp_path):
    from vetlayer.record import _REASONS

    assert index_module.END_REASONS == _REASONS


def test_a_long_or_unusable_string_is_stored_as_null(tmp_path):
    def edit(events):
        events[0]["t"] = "2" * 201
        request = of_kind(events, "request")[-1]
        request["args_hash"] = "h" * 201
        request["t"] = ["not", "text"]

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [session] = table(tmp_path / "index.db", "sessions")
    [call] = table(tmp_path / "index.db", "calls")
    assert session["started"] is None
    assert (call["args_hash"], call["t"]) == (None, None)


def test_a_directory_named_like_a_session_is_skipped(tmp_path):
    keep = good(tmp_path)
    (sessions_dir(tmp_path) / "s_dir.jsonl").mkdir()
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert table(tmp_path / "index.db", "sessions")[0]["id"] == keep


def test_a_symlink_is_never_followed(tmp_path):
    keep = good(tmp_path)
    outside = tmp_path / "outside"
    session_id, _ = recorded(outside)
    target = outside / "sessions" / f"{session_id}.jsonl"
    (sessions_dir(tmp_path) / f"{session_id}.jsonl").symlink_to(target)
    (sessions_dir(tmp_path) / "s_dangling.jsonl").symlink_to(outside / "missing")
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 2)
    assert [row["id"] for row in table(tmp_path / "index.db", "sessions")] == [keep]


def test_a_symlink_made_after_the_listing_is_not_followed(tmp_path, monkeypatch):
    keep = good(tmp_path)
    outside = tmp_path / "outside"
    session_id, _ = recorded(outside)
    target = outside / "sessions" / f"{session_id}.jsonl"
    link = sessions_dir(tmp_path) / f"{session_id}.jsonl"
    link.write_bytes(b"")
    real_open = os.open

    def swap(path, flags, *args, **kwargs):
        if Path(path) == link:
            link.unlink()
            link.symlink_to(target)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap)
    result = reindex(tmp_path)
    assert result.files_skipped == 1
    assert [row["id"] for row in table(tmp_path / "index.db", "sessions")] == [keep]


def test_a_named_pipe_does_not_hang_the_build(tmp_path):
    good(tmp_path)
    os.mkfifo(sessions_dir(tmp_path) / "s_pipe.jsonl")
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_an_unreadable_file_is_skipped(tmp_path):
    keep = good(tmp_path)
    session_id, events = recorded(tmp_path / "scratch")
    path = plant(tmp_path, f"{session_id}.jsonl", events)
    path.chmod(0)
    try:
        result = reindex(tmp_path)
    finally:
        path.chmod(0o600)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert table(tmp_path / "index.db", "sessions")[0]["id"] == keep


def test_files_that_are_not_session_files_are_ignored(tmp_path):
    good(tmp_path)
    plant(tmp_path, "notes.txt", b"hello")
    plant(tmp_path, "s_x.jsonl.bak", b"hello")
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 0)


def test_files_past_the_cap_are_counted_and_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_FILES", 2)
    for name in ("s_a", "s_b", "s_c", "s_d"):
        plant(tmp_path, f"{name}.jsonl", b"")
    result = reindex(tmp_path)
    assert result.files_skipped == 4 and result.over_cap == 2


def test_the_distinct_tool_names_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_DISTINCT_TOOLS", 3)
    good(tmp_path)
    result = reindex(tmp_path)
    assert result.tools == 3 and result.calls == 1


def test_a_missing_sessions_directory_is_an_empty_index(tmp_path):
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped, result.calls, result.tools) == (0, 0, 0, 0)
    assert table(tmp_path / "index.db", "sessions") == []


# --- what the recorder's request event and note say -------------------------


def last_request(events):
    return of_kind(events, "request")[-1]


def test_a_call_takes_is_write_from_its_own_request(tmp_path):
    def edit(events):
        assert last_request(events)["class"] == "read"
        last_request(events)["class"] = "write"

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [call] = table(tmp_path / "index.db", "calls")
    assert call["is_write"] == 1
    tools = {row["name"]: row for row in table(tmp_path / "index.db", "tools_seen")}
    assert tools["search_tickets"]["is_write"] == 0


@pytest.mark.parametrize("value", ["WRITE", "Read", 1, 0, True, "w" * 5000, None, ["write"], {}])
def test_a_class_outside_the_set_is_unknown(tmp_path, value):
    def edit(events):
        last_request(events)["class"] = value

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [call] = table(tmp_path / "index.db", "calls")
    assert call["is_write"] is None


def test_a_request_without_a_class_is_unknown(tmp_path):
    def edit(events):
        del last_request(events)["class"]

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "calls")[0]["is_write"] is None


def test_the_class_flips_between_two_listings(tmp_path):
    session = Session(tmp_path)
    session.list_tools([tool("get_bike", ["bike_id"])])
    session.call("get_bike", {})
    session.list_tools([tool("get_bike", ["bike_id"], annotations={"destructiveHint": True})])
    session.call("get_bike", {})
    session.close()
    reindex(tmp_path)
    assert [row["is_write"] for row in table(tmp_path / "index.db", "calls")] == [0, 1]
    [row] = table(tmp_path / "index.db", "tools_seen")
    assert row["is_write"] == 1


def test_an_unlisted_call_has_no_class(tmp_path):
    session = Session(tmp_path)
    session.call("mystery")
    session.close()
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "calls")[0]["is_write"] is None


def sized_session(directory):
    """A session whose `tools` event had to shrink to a size marker, so it names no tool."""
    session = Session(directory)
    listed = [tool("get_bike", ["bike_id"]), tool("delete_ticket", ["id"])]
    listed += [tool(f"filler_{n:04d}_" + "x" * 180, []) for n in range(500)]
    session.list_tools(listed)
    session.call("get_bike", {})
    session.call("delete_ticket", {})
    session.call("get_bike", {})
    session.close()
    return session


def test_a_class_comes_from_the_request_when_the_tools_event_is_a_size_marker(tmp_path):
    session = sized_session(tmp_path)
    [event] = session.of_kind("tools")
    assert isinstance(event["tools"], str)
    reindex(tmp_path)
    assert [row["is_write"] for row in table(tmp_path / "index.db", "calls")] == [0, 1, 0]
    rows = {row["name"]: row for row in table(tmp_path / "index.db", "tools_seen")}
    assert rows["get_bike"]["is_write"] == 0 and rows["delete_ticket"]["is_write"] == 1
    assert rows["get_bike"]["listed"] == 0 and rows["get_bike"]["calls"] == 2


def test_the_most_recent_call_gives_the_class_of_a_tool_never_listed_by_name(tmp_path):
    session = sized_session(tmp_path)
    path = session.recorder.path
    events = [json.loads(line) for line in path.read_text().splitlines()]
    requests = [e for e in events if e["kind"] == "request" and e.get("tool") == "get_bike"]
    requests[0]["class"] = "write"
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    reindex(tmp_path)
    rows = {row["name"]: row for row in table(tmp_path / "index.db", "tools_seen")}
    assert rows["get_bike"]["is_write"] == 0


def test_a_listing_wins_over_the_class_of_a_call(tmp_path):
    def edit(events):
        last_request(events)["class"] = "write"

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    rows = {row["name"]: row for row in table(tmp_path / "index.db", "tools_seen")}
    assert rows["search_tickets"]["is_write"] == 0


def test_a_note_is_known_and_counts_for_the_last_event(tmp_path):
    def edit(events):
        events.pop()
        events.append(
            {
                "t": "2030-01-01T00:00:00.000Z",
                "session": events[0]["session"],
                "seq": 99,
                "kind": "note",
                "what": "upstream_stdin_closed",
            }
        )

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert result.lines_skipped == 0
    [row] = table(tmp_path / "index.db", "sessions")
    assert row["last_event"] == "2030-01-01T00:00:00.000Z"


@pytest.mark.parametrize("what", ["something_else", 5, None, ["upstream_stdin_closed"], ""])
def test_a_note_with_another_what_is_a_skipped_line(tmp_path, what):
    def edit(events):
        events.append({"session": events[0]["session"], "kind": "note", "what": what})

    planted_copy(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1


def test_a_note_without_what_is_a_skipped_line(tmp_path):
    def edit(events):
        events.append({"session": events[0]["session"], "kind": "note"})

    planted_copy(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1


def test_a_session_end_with_pairing_stopped_is_fine(tmp_path):
    def edit(events):
        events[-1]["pairing_stopped"] = {"client": None, "server": {"seq": 4, "cause": "id"}}

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert result.lines_skipped == 0
    assert table(tmp_path / "index.db", "sessions")[0]["end_reason"] == "close"


@pytest.mark.parametrize("stamp", ["yesterday", "2030-01-01", "2030-01-01T00:00:00Z", 5, ["x"]])
def test_a_timestamp_not_in_the_recorders_format_is_null(tmp_path, stamp):
    def edit(events):
        events[0]["t"] = stamp
        events[-1]["t"] = stamp
        last_request(events)["t"] = stamp
        of_kind(events, "tools")[0]["t"] = stamp

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [session] = table(tmp_path / "index.db", "sessions")
    [call] = table(tmp_path / "index.db", "calls")
    assert (session["started"], session["ended"], call["t"]) == (None, None, None)
    for row in table(tmp_path / "index.db", "tools_seen"):
        assert (row["first_seen"], row["last_seen"]) == (None, None)


def test_an_unpaired_response_with_a_matching_id_is_not_attached(tmp_path):
    def edit(events):
        response = response_of(events)
        for key in ("method", "tool"):
            del response[key]
        response["unpaired"] = "ambiguous"

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [call] = table(tmp_path / "index.db", "calls")
    assert (call["ok"], call["ms"], call["bytes"]) == (None, None, None)


def test_a_response_that_says_unpaired_is_not_attached_even_with_a_method(tmp_path):
    def edit(events):
        response_of(events)["unpaired"] = "gap"

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "calls")[0]["ok"] is None


# --- names and paths that cannot be used ------------------------------------------


def test_a_file_name_that_is_not_utf8_is_skipped_and_counted(tmp_path, monkeypatch):
    keep = good(tmp_path)
    bad = "s_\udcff"
    start = {
        "t": "2026-03-04T05:06:07.009Z",
        "session": bad,
        "seq": 0,
        "kind": "session_start",
        "v": 1,
    }
    line = (json.dumps(start) + "\n").encode("ascii")
    real_files = index_module._session_files
    real_open = index_module._open_regular

    def files(directory):
        names, over = real_files(directory)
        return sorted([*names, bad + ".jsonl"]), over

    def opener(path):
        return io.BytesIO(line) if path.name == bad + ".jsonl" else real_open(path)

    monkeypatch.setattr(index_module, "_session_files", files)
    monkeypatch.setattr(index_module, "_open_regular", opener)
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert table(tmp_path / "index.db", "sessions")[0]["id"] == keep


def test_any_exception_in_the_build_is_a_fixed_error_and_keeps_the_old_index(tmp_path, monkeypatch):
    good(tmp_path)
    reindex(tmp_path)
    before = (tmp_path / "index.db").read_bytes()

    def broken(connection, session):
        raise UnicodeEncodeError("utf-8", "x", 0, 1, "surrogates not allowed")

    monkeypatch.setattr(index_module, "_insert_session", broken)
    with pytest.raises(index_module.ReindexError) as caught:
        reindex(tmp_path)
    assert str(caught.value) == index_module.FAILED
    assert (tmp_path / "index.db").read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["index.db", "sessions"]


def test_an_exception_while_reading_a_file_skips_that_file(tmp_path, monkeypatch):
    keep = good(tmp_path)
    plant(tmp_path, "s_zzz.jsonl", b"x")
    real = index_module._read

    def read(handle, name):
        if name == "s_zzz":
            raise RuntimeError("anything")
        return real(handle, name)

    monkeypatch.setattr(index_module, "_read", read)
    result = reindex(tmp_path)
    assert (result.sessions, result.files_skipped) == (1, 1)
    assert table(tmp_path / "index.db", "sessions")[0]["id"] == keep


def test_each_session_is_written_before_the_next_file_is_read(tmp_path, monkeypatch):
    for _ in range(3):
        good(tmp_path)
    order = []
    real_read, real_insert = index_module._read, index_module._insert_session

    def read(handle, name):
        order.append("read")
        return real_read(handle, name)

    def insert(connection, session):
        order.append("insert")
        return real_insert(connection, session)

    monkeypatch.setattr(index_module, "_read", read)
    monkeypatch.setattr(index_module, "_insert_session", insert)
    reindex(tmp_path)
    assert order == ["read", "insert"] * 3


@pytest.mark.skipif(os.geteuid() == 0, reason="root can search any directory")
def test_a_directory_under_an_unsearchable_parent_is_a_fixed_error(tmp_path):
    locked = tmp_path / "locked"
    (locked / "inner").mkdir(parents=True)
    locked.chmod(0)
    try:
        with pytest.raises(index_module.ReindexError) as caught:
            reindex(locked / "inner")
    finally:
        locked.chmod(0o700)
    assert str(caught.value) == index_module.CANNOT_READ


def test_a_directory_name_that_is_too_long_is_a_fixed_error(tmp_path):
    with pytest.raises(index_module.ReindexError) as caught:
        reindex(tmp_path / ("n" * 3000))
    assert str(caught.value) == index_module.CANNOT_READ
