"""Through the real stdio proxy, then `vetlayer reindex` and `vetlayer report`: what the report says
of calls the guard held or confirmed on lines the recorder could not write as a request.

Each session runs against the upstream that writes down every byte it receives, and ends by
comparing that log and the client's stream, byte for byte, with what it expected. The expected
texts in `tests/fixtures/report/guard_proxy_*.txt` are parts of the report with the session
times left out; write them again by running this file, `uv run python
tests/test_proxy_guard_report_count.py`, never by hand.
"""

import json
import re
from pathlib import Path

from guard_proxy_support import Session, call, config, line, stub_line
from test_cli import invoke
from test_proxy_guard_recording import LISTED, list_tools

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "report"
META = {"_Meta": {}}  # a look-alike of `_meta`: the recorder writes the call as an `other` event
FAILED = {"isError": True, "content": [{"type": "text", "text": "no such ticket"}]}


def tools_call(arguments: dict, request_id: object, params: dict | None = None) -> dict:
    message = call("delete_ticket", arguments, request_id)
    message["params"].update(params or {})
    return message


def confirm(session: Session, arguments: dict, request_id: object, held_id: object, **options):
    """Hold the call, then confirm it; `params` go on both lines, `confirm_id` is the id of the
    confirming line, and `answer` is what the upstream answers it with."""
    params = options.get("params")
    token = session.held(line(tools_call(arguments, held_id, params)), held_id)
    confirming = tools_call({**arguments, "confirm_token": token}, request_id, params)
    answer = options.get("answer")
    session.passes_rewritten(
        line(confirming),
        line(tools_call(arguments, request_id, params)),
        stub_line(request_id, "tools/call") if answer is None else answer,
    )


def failed_confirmed_call(tmp_path: Path) -> Path:
    """A call held and confirmed with a look-alike of `_meta` on both lines; the server answers
    the confirmed call with a tool error."""
    reply = json.dumps({"jsonrpc": "2.0", "id": 3, "result": FAILED}).encode() + b"\n"
    with Session(tmp_path, config(), answers={"3": reply.decode().rstrip("\n")}) as session:
        session.works(1)
        confirm(session, {"ticket_id": 7}, 3, 2, params=META, answer=reply)
        session.finish()
    return session.directory


def five_never_confirmed(tmp_path: Path) -> Path:
    """Five calls held and never confirmed, each with other arguments, and a sixth held and
    confirmed with an id of the other kind on the confirming line."""
    with Session(tmp_path, config()) as session:
        session.works(1)
        for number in range(1, 6):
            session.held(line(tools_call({"ticket_id": number}, number + 1)), number + 1)
        confirm(session, {"ticket_id": 6}, "c6", 7)
        session.finish()
    return session.directory


def held_outside_alone(tmp_path: Path) -> Path:
    """A call held with an id of the other kind, in a session where nothing is confirmed."""
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.held(line(tools_call({"ticket_id": 7}, "h2")), "h2")
        session.works(3)
        session.finish()
    return session.directory


def confirmed_outside(tmp_path: Path) -> Path:
    """With a recorded tool list: a call held as a request and confirmed with an id of the other
    kind on the confirming line; the server runs it once."""
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        session.works(1)
        list_tools(session)
        confirm(session, {"ticket_id": 7}, "c3", 2)
        session.finish()
    return session.directory


def confirmed_twice(tmp_path: Path, outside: bool = True) -> Path:
    """With a recorded tool list: the same call held and confirmed as a request, then held again
    and confirmed with an id of the other kind on the confirming line (as a request too, without
    `outside`); the server runs it twice."""
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        session.works(1)
        list_tools(session)
        confirm(session, {"ticket_id": 7}, 3, 2)
        confirm(session, {"ticket_id": 7}, "c5" if outside else 5, 4)
        session.finish()
    return session.directory


def meta_both_listed(tmp_path: Path) -> Path:
    """With a recorded tool list: a call held and confirmed with a look-alike of `_meta` on both
    lines; the server runs it once, and no line of the call is recorded as a request."""
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        session.works(1)
        list_tools(session)
        confirm(session, {"ticket_id": 7}, 3, 2, params=META)
        session.finish()
    return session.directory


def held_outside_listed(tmp_path: Path) -> Path:
    """With a recorded tool list: a call held with an id of the other kind, and nothing
    confirmed."""
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        session.works(1)
        list_tools(session)
        session.held(line(tools_call({"ticket_id": 7}, "h2")), "h2")
        session.works(3)
        session.finish()
    return session.directory


def unguarded_unrecorded(tmp_path: Path, directory: Path | None = None) -> Path:
    """With a recorded tool list and only `delete_ticket` guarded: one call of `post_tickets`
    with an id of 2**31, which the guard passes on and the recorder writes as an `other`
    event; the server runs it."""
    guard = config(tools=frozenset({"delete_ticket"}))
    with Session(tmp_path, guard, answers={"9": LISTED}, directory=directory) as session:
        session.works(1)
        list_tools(session)
        data = line(call("post_tickets", {"ticket_id": 7}, 2**31))
        session.passes(data, stub_line(2**31, "tools/call"))
        session.finish()
    return session.directory


def both_kinds(tmp_path: Path) -> Path:
    """With a recorded tool list: a call held as a request and confirmed with an id of the other
    kind, then an unguarded call with an id of -1; the server runs both."""
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        session.works(1)
        list_tools(session)
        confirm(session, {"ticket_id": 7}, "c3", 2)
        data = line(call("get_tickets", {"status": "open"}, -1))
        session.passes(data, stub_line(-1, "tools/call"))
        session.finish()
    return session.directory


def nothing_differs(tmp_path: Path) -> Path:
    """With a recorded tool list: an unguarded call and a call held and confirmed, each recorded
    as a request; the guard's count agrees with the recording."""
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        session.works(1)
        list_tools(session)
        data = line(call("get_tickets", {"status": "open"}, 2))
        session.passes(data, stub_line(2, "tools/call"))
        confirm(session, {"ticket_id": 7}, 4, 3)
        session.finish()
    return session.directory


def one_without_the_count(tmp_path: Path) -> Path:
    """The session of `unguarded_unrecorded`, and beside it the same session again whose end has
    no count, as a proxy that does not write it would leave it."""
    directory = tmp_path / "recording"
    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    unguarded_unrecorded(tmp_path / "first", directory)
    before = set((directory / "sessions").glob("*.jsonl"))
    unguarded_unrecorded(tmp_path / "second", directory)
    (path,) = set((directory / "sessions").glob("*.jsonl")) - before
    events = [json.loads(text) for text in path.read_text().splitlines()]
    assert events[-1]["kind"] == "session_end"
    del events[-1]["guard_passed_on"]
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    return directory


def report(directory: Path, *options: str) -> str:
    result = invoke("reindex", "--dir", str(directory))
    assert result.exit_code == 0, result.stderr
    result = invoke("report", "--dir", str(directory), *options)
    assert result.exit_code == 0 and result.stderr == ""
    return result.stdout


def timeless(text: str) -> str:
    return re.sub(r"session start: \S+", "session start: <time>", text)


def section(text: str, number: int) -> str:
    start = text.index(f"\n{number}. ") + 1
    end = text.find(f"\n{number + 1}. ", start)
    return timeless(text[start : None if end < 0 else end + 1])


def whole(text: str) -> str:
    return timeless(text)


CASES = {
    "guard_proxy_failed_confirmed_totals.txt": (failed_confirmed_call, 1),
    "guard_proxy_five_never_confirmed_section.txt": (five_never_confirmed, 9),
    "guard_proxy_held_outside_alone_section.txt": (held_outside_alone, 9),
    "guard_proxy_confirmed_outside_report.txt": (confirmed_outside, None),
    "guard_proxy_confirmed_twice_report.txt": (confirmed_twice, None),
    "guard_proxy_meta_both_listed_report.txt": (meta_both_listed, None),
    "guard_proxy_held_outside_listed_report.txt": (held_outside_listed, None),
    "guard_proxy_unguarded_unrecorded_report.txt": (unguarded_unrecorded, None),
    "guard_proxy_both_kinds_report.txt": (both_kinds, None),
    "guard_proxy_nothing_differs_report.txt": (nothing_differs, None),
    "guard_proxy_one_without_the_count_report.txt": (one_without_the_count, None),
}
# The sections that count the calls passed on and recorded as requests alone; section 6 counts
# the calls recorded as requests, held ones too.
ROWS_ALONE = (2, 3, 4, 5, 7)
SCOPE = "This section counts the calls recorded as requests."
PASSED_ONE = f"{SCOPE} 1 call passed on (section 1) is not among them."
LINES = f"{SCOPE} Lines not recorded as a request are not among them (section 9):"
HELD_ONE = f"{LINES} 1 line of a held call."
CONFIRMED_ONE = f"{LINES} 1 line of a confirmed call."
BOTH_ONE = f"{LINES} 1 line of a held call and 1 of a confirmed call."
SECTIONS_2_TO_7 = (
    "Sections 2 to 7 are about the calls recorded as requests: a call on a line not recorded as a "
    "request has no tool and no arguments in the recording, and is not counted there."
)
SECTION_6 = (
    "Section 6 is about the calls recorded as requests: a call held on a line not recorded as a "
    "request has no tool and no arguments in the recording, and is not counted there."
)


def produced(name: str, tmp_path: Path) -> str:
    make, number = CASES[name]
    text = report(make(tmp_path))
    return whole(text) if number is None else section(text, number)


def head(text: str, number: int) -> str:
    """The first paragraph of a section, on one line."""
    return flat(section(text, number).split("\n", 1)[1].split("\n\n", 1)[0])


def last(text: str, number: int) -> str:
    """The last paragraph of a section, on one line."""
    return flat(section(text, number).rstrip("\n").rsplit("\n\n", 1)[1])


def scoped(text: str) -> dict[int, str]:
    """The sections that open with a line on the calls recorded as requests, with that line."""
    return {
        number: head(text, number)
        for number in range(2, 10)
        if head(text, number).startswith(SCOPE)
    }


# A call confirmed on a line not recorded as a request


def test_a_confirmed_call_outside_the_rows_is_a_call_with_no_recorded_response(tmp_path):
    directory = failed_confirmed_call(tmp_path)
    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines()]
    confirmed = [e for e in events if e.get("guard") == "confirmed"]
    assert [e["kind"] for e in confirmed] == ["other"]
    (answered,) = [e for e in events if e["kind"] == "response" and e.get("id") == 3]
    # The answer, a tool error, is not paired with the call: the recorder cannot tell it is one.
    assert answered["unpaired"] == "gap" and "error" not in answered
    totals = json.loads(report(directory, "--json"))["totals"]
    assert totals["tool_calls"] == 1 and totals["tool_calls_not_recorded_as_request"] == 1
    assert (totals["errors"], totals["no_response"]) == (0, 1)
    text = report(directory)
    assert "  Calls passed on with no recorded response: 1\n" in text
    assert section(text, 1) == (FIXTURES / "guard_proxy_failed_confirmed_totals.txt").read_text()


# The sections that count the calls recorded as requests alone


def flat(text: str) -> str:
    return " ".join(text.split())


def test_a_call_confirmed_outside_the_rows_is_set_apart_in_each_section_of_the_rows(tmp_path):
    directory = confirmed_outside(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert data["totals"]["tool_calls"] == 1
    assert data["totals"]["tool_calls_not_recorded_as_request"] == 1
    assert data["tools"] == [] and data["sessions_ending_in_error"]["sessions_with_calls"] == 0
    text = report(directory)
    assert last(text, 1) == SECTIONS_2_TO_7
    assert scoped(text) == {**dict.fromkeys(ROWS_ALONE, PASSED_ONE), 6: CONFIRMED_ONE}
    expected = (FIXTURES / "guard_proxy_confirmed_outside_report.txt").read_text()
    assert whole(text) == expected


def test_a_call_confirmed_as_a_request_and_again_outside_the_rows_is_set_apart(tmp_path):
    directory = confirmed_twice(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert data["totals"]["tool_calls"] == 2
    assert data["totals"]["tool_calls_not_recorded_as_request"] == 1
    assert data["pairs"] == [] and data["repeated_calls"] == []
    text = report(directory)
    assert last(text, 1) == SECTIONS_2_TO_7
    assert scoped(text) == {**dict.fromkeys(ROWS_ALONE, PASSED_ONE), 6: CONFIRMED_ONE}
    expected = (FIXTURES / "guard_proxy_confirmed_twice_report.txt").read_text()
    assert whole(text) == expected


def test_a_tool_whose_call_is_outside_the_rows_is_listed_as_never_called_under_the_line(tmp_path):
    directory = meta_both_listed(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert data["totals"]["tool_calls_not_recorded_as_request"] == 1
    assert data["guard"]["outside_requests"] == {"held": 1, "confirmed": 1}
    assert "delete_ticket" in data["never_called"]["tools"]
    text = report(directory)
    assert last(text, 1) == SECTIONS_2_TO_7
    assert scoped(text) == {**dict.fromkeys(ROWS_ALONE, PASSED_ONE), 6: BOTH_ONE}
    assert "\n  delete_ticket\n" in section(text, 6)
    expected = (FIXTURES / "guard_proxy_meta_both_listed_report.txt").read_text()
    assert whole(text) == expected


def test_a_call_held_outside_the_rows_alone_is_set_apart_in_section_6_alone(tmp_path):
    directory = held_outside_listed(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert "tool_calls_not_recorded_as_request" not in data["totals"]
    assert data["guard"]["outside_requests"] == {"held": 1, "confirmed": 0}
    assert "delete_ticket" in data["never_called"]["tools"]
    text = report(directory)
    assert last(text, 1) == SECTION_6
    assert scoped(text) == {6: HELD_ONE}
    assert "\n  delete_ticket\n" in section(text, 6)
    expected = (FIXTURES / "guard_proxy_held_outside_listed_report.txt").read_text()
    assert whole(text) == expected


UNRECORDED_LINE = (
    "  Calls passed on by the guard's count and not recorded as a call passed on: {} (section 9)\n"
)
UNRECORDED_SENTENCE = (
    "Sections 2 to 7 are about the calls recorded as requests. A call passed on that is not "
    "among them, because its line was written as another kind of event, was lost with no word of "
    "the guard or with a word that could not be written, or was left out by the index, has no "
    "tool and no arguments in what the report reads, and is not counted there."
)
UNRECORDED_ONE = (
    f"{SCOPE} 1 call passed on by the guard and not recorded as a call passed on (section 9) is "
    "not among them."
)
WRITES_ONE = (
    "This is judged from the calls recorded as requests. 1 call the guard passed on is not "
    "recorded as a call passed on and is not judged here; it may be a call to a tool VetLayer "
    "classes as a write that the guard does not guard."
)
WRITES_TWO = (
    "This is judged from the calls recorded as requests. 2 calls the guard passed on are not "
    "recorded as calls passed on and are not judged here; among them may be calls to tools "
    "VetLayer classes as a write that the guard does not guard."
)
MAY_HAVE_MORE = "A session without the guard's count (section 9) may have more."
PAIRING_ONE = (
    "counted above as a call with no recorded response: whether it returned an error is not "
    "known. The 1 call the guard passed on that is not recorded as a call passed on is not "
    "counted there: whether it was answered is not known. The responses include"
)
WRITES_NONE = (
    "In sessions recorded with the guard on, no call to a tool VetLayer classes as a write went "
    "without a decision of the guard."
)


def paragraphs(text: str) -> list[str]:
    return [flat(part) for part in text.split("\n\n")]


def test_an_unguarded_call_not_recorded_as_a_call_is_set_apart_in_sections_1_to_7_and_9(tmp_path):
    directory = unguarded_unrecorded(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert data["totals"]["tool_calls"] == 0
    assert "tool_calls_not_recorded_as_request" not in data["totals"]
    assert data["guard"]["guard_count"]["not_recorded"] == 1
    assert "post_tickets" in data["never_called"]["tools"]
    text = report(directory)
    assert "  Tool calls passed on: 0\n" + UNRECORDED_LINE.format(1) in text
    assert last(text, 1) == UNRECORDED_SENTENCE
    assert scoped(text) == {**dict.fromkeys(ROWS_ALONE, PASSED_ONE), 6: UNRECORDED_ONE}
    nine = paragraphs(section(text, 9))
    assert nine[nine.index(WRITES_NONE) + 1] == WRITES_ONE
    assert PAIRING_ONE in flat(section(text, 8))
    expected = (FIXTURES / "guard_proxy_unguarded_unrecorded_report.txt").read_text()
    assert whole(text) == expected


def test_a_call_confirmed_outside_and_an_unguarded_call_not_recorded_are_counted_apart(tmp_path):
    directory = both_kinds(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert data["totals"]["tool_calls"] == 1
    assert data["totals"]["tool_calls_not_recorded_as_request"] == 1
    assert data["guard"]["guard_count"]["not_recorded"] == 1
    assert data["guard"]["guard_count"]["passed_on_by_guard"] == 2
    text = report(directory)
    assert (
        "  Of them, on lines not recorded as a request for a tool call: 1\n"
        + UNRECORDED_LINE.format(1)
        in text
    )
    assert last(text, 1) == UNRECORDED_SENTENCE
    two = f"{SCOPE} 2 calls passed on (section 1) are not among them."
    six = (
        f"{LINES} 1 line of a confirmed call. Nor is 1 call passed on by the guard and not "
        "recorded as a call passed on."
    )
    assert scoped(text) == {**dict.fromkeys(ROWS_ALONE, two), 6: six}
    nine = paragraphs(section(text, 9))
    assert nine[nine.index(WRITES_NONE) + 1] == WRITES_ONE
    expected = (FIXTURES / "guard_proxy_both_kinds_report.txt").read_text()
    assert whole(text) == expected


def test_a_session_whose_count_agrees_has_no_line_on_calls_not_recorded(tmp_path):
    directory = nothing_differs(tmp_path)
    data = json.loads(report(directory, "--json"))
    assert "guard_count" not in data["guard"] and data["totals"]["tool_calls"] == 2
    text = report(directory)
    assert "recorded as requests" not in text and "not recorded as a call" not in text
    expected = (FIXTURES / "guard_proxy_nothing_differs_report.txt").read_text()
    assert whole(text) == expected


def test_the_lines_count_only_what_the_count_shows(tmp_path):
    directory = one_without_the_count(tmp_path)
    found = json.loads(report(directory, "--json"))["guard"]["guard_count"]
    assert (found["sessions_with_count"], found["sessions_without_count"]) == (1, 1)
    assert found["not_recorded"] == 1
    text = report(directory)
    assert "  Tool calls passed on: 0\n" + UNRECORDED_LINE.format(1) in text
    assert scoped(text) == {
        **dict.fromkeys(ROWS_ALONE, f"{PASSED_ONE} {MAY_HAVE_MORE}"),
        6: f"{UNRECORDED_ONE} {MAY_HAVE_MORE}",
    }
    expected = (FIXTURES / "guard_proxy_one_without_the_count_report.txt").read_text()
    assert whole(text) == expected


def test_a_report_with_no_call_outside_the_rows_says_nothing_of_them(tmp_path):
    text = report(confirmed_twice(tmp_path, outside=False))
    assert "recorded as requests" not in text
    assert "No session has two tool calls passed on." not in text


# Never confirmed, when a confirmation may be on a line not recorded as a request


def test_five_calls_no_confirmation_can_have_settled_are_never_confirmed(tmp_path):
    directory = five_never_confirmed(tmp_path)
    never = json.loads(report(directory, "--json"))["guard"]["never_confirmed"]
    assert never["held"] == 6 and never["never_confirmed"] == 5
    assert never["confirmation_not_known"] == 1 and never["never_confirmed_at_most"] == 6
    assert never["tools"] == [{"tool": "delete_ticket", "held": 6, "never_confirmed": 5}]
    text = report(directory)
    assert "  Held calls never confirmed: at least 5 and at most 6 of 6\n" in text
    expected = (FIXTURES / "guard_proxy_five_never_confirmed_section.txt").read_text()
    assert section(text, 9) == expected


def test_a_call_held_outside_the_rows_in_a_session_with_no_confirmation_is_never_confirmed(
    tmp_path,
):
    directory = held_outside_alone(tmp_path)
    never = json.loads(report(directory, "--json"))["guard"]["never_confirmed"]
    assert (never["held"], never["never_confirmed"]) == (1, 1)
    assert never["never_confirmed_tool_not_known"] == 1
    assert "confirmation_not_known" not in never
    text = report(directory)
    assert "  Held calls never confirmed: 1 of 1\n" in text
    assert (
        "  Of them, with no tool on record (on lines not recorded as a request, or lost): 1\n"
        in text
    )
    expected = (FIXTURES / "guard_proxy_held_outside_alone_section.txt").read_text()
    assert section(text, 9) == expected


if __name__ == "__main__":
    import tempfile

    for name in CASES:
        with tempfile.TemporaryDirectory() as folder:
            (FIXTURES / name).write_text(produced(name, Path(folder)), encoding="utf-8")
        print(f"wrote {FIXTURES / name}")
