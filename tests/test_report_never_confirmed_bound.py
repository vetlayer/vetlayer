"""The report's count of held calls never confirmed is a lower bound that the recording proves, and
with the held calls whose confirmation is not known it covers every call never confirmed; each
row of the table by tool is a lower bound for its tool.

By the report's definition a held call is confirmed when a later call of its session, of the same
tool with the same arguments, was confirmed. A call the recorder could not write as a request has no
tool and no arguments in the recording, so the report cannot always tell. Random sessions are made
through the real `Guard` and a real `Recorder`: calls of a few tools and arguments held, held again,
confirmed by each route and plainly, confirmations refused (`used`, `other_arguments`), sessions
whose ping and calls have str ids, and sessions that never end. Every session starts with the
tools/list of `guarded`, whose id is the int 1, so in a session of str ids the recorder writes a
call with a str id as a call whose id is of the other kind than the client's first, an `other`
event, and a call routed by the id, which then has an int id, as a request. A route can also be a
message the recorder lost and told by the guard's word alone (`Recorder.lost`), a call of the tool
`<lost>` in the report: held, confirmed or refused. The truth is worked out from what the guard
decided, with every call's tool and arguments known, and the report must say no more than it: never
confirmed <= truth <= never confirmed + not known, for each session alone, and for the sessions of a
seed together; and it counts every held call.

Some sessions are not whole: some of their held calls are off the record, lost with no word, with a
word that could not be written, on a line of the file that cannot be read, or on one that is gone.
Others are recorded over HTTP, and some of these in two recordings, with calls held in the first and
confirmed in the second. The truth is then about the held calls that are on record, each by the
calls confirmed in its own recording. The range is also compared with the one the report gives when
no session counts as whole, which does not use the difference of held and confirmed calls: the lower
ends are the same, and the upper end is never higher.
"""

import json
import random
import shutil
import sqlite3
from pathlib import Path

import pytest
import recording
from report_sessions import SHOP_TOOLS, day
from test_guard import Tokens, make
from test_report_guard import guarded
from test_report_guard_count import of

from vetlayer.report import SENTENCES, make_report, render_text

TOOLS = ("delete_ticket", "post_tickets")
# How a line is written: as a request, as an `other` event, or lost and told by its word alone.
ROUTES = ("plain", "id", "meta", "lost")
# How a held call is off the record: no message and no word, a word that was not written, a line
# that cannot be read, a line that is gone.
OFF = ("unsaid", "unwritten", "torn", "gone")
META = {"_Meta": {}}  # a look-alike of `_meta`: the recorder writes the call as an `other` event
SEEDS = range(60)
HELD = "<held calls>"  # the key of the held calls in all beside the tools of a truth
SESSIONS = range(1, 4)


def tools_call(name: str, arguments: dict, request_id: object, route: str) -> dict:
    params = {"name": name, "arguments": arguments, **(META if route == "meta" else {})}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}


class Made:
    """One session of calls decided by a guard and handed to a recorder, as the stdio proxy hands
    them; `said` is every held and confirmed call in order, with its tool and arguments, and
    `("off", ...)` for a held call that is off the record. Over `http` the recorder is one of that
    transport, and `record_again` goes on in another recording: `recordings` has what was said in
    each, and `said` is the last of them. The
    client's ids are ints, or with `str_first` strs; a route by the id gives a call an id of the
    other kind. The session's first id is the int 1 of the tools/list of `guarded`, so with
    `str_first` a call with a str id is of the other kind than that first id."""

    def __init__(
        self, directory: Path, number: int, str_first: bool = False, http: bool = False
    ) -> None:
        self.tokens = Tokens()
        self.guard = make(tokens=self.tokens)
        self.directory, self.number, self.http = directory, number, http
        self.session = over_http(directory, number) if http else guarded(directory, number)
        self.str_first = str_first
        self.ids = iter(range(10, 10_000))
        self.issued = 0
        self.open: list[tuple[int, str, dict, str]] = []  # token, tool, arguments, route
        self.spent: list[tuple[int, str, dict, str]] = []
        self.said: list[tuple[str, str, str]] = []
        self.recordings = [self.said]
        self.damage: list[tuple[int, str]] = []  # line of the file, how it is off the record
        self.done = {"str first"} if str_first else set()  # what the session holds beside calls
        ping = {"jsonrpc": "2.0", "id": "p1" if str_first else 1, "method": "ping"}
        self.line(ping, "forward")

    def line(
        self, message: dict, kind: str, cause: str | None = None, lost: bool = False
    ) -> object:
        decision = self.guard.decide(message)
        assert decision.kind == kind or decision.guard == kind, decision
        assert cause is None or decision.cause == cause, decision
        if cause:
            self.done.add(cause)
        if lost:
            self.done.add(f"lost {decision.guard}")
            self.session.recorder.lost("client", guard=decision.guard, cause=decision.cause)
            return decision
        told = {} if decision.guard is None else {"guard": decision.guard}
        self.session.recorder.message("client", message, **told)
        return decision

    def request_id(self, route: str) -> object:
        number = next(self.ids)
        as_str = self.str_first != (route == "id")  # an id of the other kind is an `other` event
        return f"s{number}" if as_str else number

    def hold(self, name: str, arguments: dict, route: str, off: str | None = None) -> None:
        message = tools_call(name, arguments, self.request_id(route), route)
        if off in ("unsaid", "unwritten"):
            assert self.guard.decide(message).guard == "held"
            recorder = self.session.recorder
            recorder.lost("client") if off == "unsaid" else recorder.guard_incomplete(1)
        else:
            self.line(message, "held", lost=route == "lost")
        if off in ("torn", "gone"):
            self.damage.append((len(self.session.events()) - 1, off))
        self.open.append((self.issued, name, arguments, route))
        self.issued += 1
        word = "off" if off else "held"
        self.said.append((word, name, json.dumps(arguments, sort_keys=True)))
        if off:
            self.done.add(off)

    def confirming(self, held: tuple[int, str, dict, str], route: str, arguments: dict) -> dict:
        """A confirmation of a proposal. A route by params goes on both lines of a call, as the
        guard refuses a confirmation whose params differ; a route by the id, and a lost message,
        can go on either."""
        token, name, _, held_route = held
        route = "meta" if held_route == "meta" else route if route != "meta" else "plain"
        arguments = {**arguments, "confirm_token": self.tokens.token(token)}
        return tools_call(name, arguments, self.request_id(route), route)

    def confirm(self, place: int, route: str) -> None:
        held = self.open.pop(place)
        _, name, arguments, _ = held
        lost = route == "lost" and held[3] != "meta"
        self.line(self.confirming(held, route, arguments), "confirmed", lost=lost)
        self.spent.append(held)
        self.said.append(("confirmed", name, json.dumps(arguments, sort_keys=True)))

    def refuse_used(self, place: int, route: str) -> None:
        held = self.spent[place]
        lost = route == "lost" and held[3] != "meta"
        self.line(self.confirming(held, route, held[2]), "refused", "used", lost=lost)

    def refuse_other_arguments(self, place: int, route: str) -> None:
        """The refusal spends the token: the proposal can no longer be confirmed."""
        held = self.open.pop(place)
        self.spent.append(held)
        other = {"ticket_id": held[2]["ticket_id"] + 10}
        lost = route == "lost" and held[3] != "meta"
        self.line(self.confirming(held, route, other), "refused", "other_arguments", lost=lost)

    def record_again(self) -> None:
        """The same client goes on in another recording, as after a restart of the HTTP proxy's."""
        assert self.http
        self.session.close()
        self.session = over_http(self.directory, self.number)
        self.said = []
        self.recordings.append(self.said)
        self.done.add("two recordings")

    def close(self) -> None:
        count = {} if self.http else {"guard_passed_on": self.guard.forwarded_calls}
        self.session.close(**count)

    def spoil(self) -> None:
        """Tear or take out the lines of the held calls that are to be off the record so."""
        path = self.session.recorder.path
        lines = path.read_text().splitlines()
        for at, how in reversed(self.damage):
            if how == "gone":
                del lines[at]
            else:
                lines[at] = lines[at][:-10]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def over_http(directory: Path, number: int):
    """As `guarded`, by the recorder of a proxy over HTTP."""
    saved, recording.START = recording.START, day(number)
    try:
        session = recording.Session(directory, token_param="confirm_token", transport="http")
    finally:
        recording.START = saved
    session.list_tools(SHOP_TOOLS)
    return session


def never_confirmed(said: list[tuple[str, str, str]]) -> dict[str, int]:
    """By the report's definition, per tool: the held calls with no later confirmed call of the
    same tool and the same arguments."""
    found = dict.fromkeys(TOOLS, 0)
    for place, (word, name, arguments) in enumerate(said):
        if word == "held" and ("confirmed", name, arguments) not in said[place + 1 :]:
            found[name] += 1
    return found


def random_session(directory: Path, number: int, chance: random.Random) -> Made:
    """A random session: three in five are whole when they end, one in five is over HTTP, and in
    one in five about half of the held calls are off the record, each in the same way."""
    kind = chance.random()
    made = Made(directory, number, str_first=chance.random() < 0.3, http=0.6 <= kind < 0.8)
    way = chance.choice(OFF) if kind >= 0.8 else None
    if made.http:
        made.done.add("http")
    for _ in range(chance.randint(1, 9)):
        step = chance.random()
        off = way if chance.random() < 0.5 else None
        if made.http and chance.random() < 0.1:
            made.record_again()
        if made.open and chance.random() < 0.2:
            _, name, arguments, _ = chance.choice(made.open)
            made.hold(name, arguments, chance.choice(ROUTES), off)
            made.done.add("held again")
        elif made.open and step < 0.35:
            made.confirm(chance.randrange(len(made.open)), chance.choice(ROUTES))
        elif made.spent and step < 0.45:
            made.refuse_used(chance.randrange(len(made.spent)), chance.choice(ROUTES))
        elif made.open and step < 0.55:
            made.refuse_other_arguments(chance.randrange(len(made.open)), chance.choice(ROUTES))
        else:
            arguments = {"ticket_id": chance.randint(1, 3)}
            made.hold(chance.choice(TOOLS), arguments, chance.choice(ROUTES), off)
    if chance.random() < 0.85:
        made.close()
    else:
        made.done.add("no end")
    made.spoil()
    return made


def stated(directory: Path) -> tuple[int, int, int]:
    never = make_report(directory).data["guard"]["never_confirmed"]
    return never["held"], never["never_confirmed"], never.get("confirmation_not_known", 0)


def rows(directory: Path) -> dict[str, int]:
    never = make_report(directory).data["guard"]["never_confirmed"]
    return {row["tool"]: row["never_confirmed"] for row in never["tools"]}


def held_calls(said: list[tuple[str, str, str]]) -> int:
    return sum(word == "held" for word, _, _ in said)


def seeded(directory: Path, seed: int) -> tuple[list[tuple[Path, dict[str, int]]], set[str]]:
    """The sessions of a seed, each alone in a folder, then all of them in one folder; each
    folder with the truth for it, per tool and, under `HELD`, the held calls in all; and what
    the sessions hold beside calls."""
    chance = random.Random(seed)
    made, done = [], set()
    for number in SESSIONS:
        folder = directory / f"session-{number}"
        session = random_session(folder, number, chance)
        truth = dict.fromkeys((*TOOLS, HELD), 0)
        for said in session.recordings:
            for name, n in {**never_confirmed(said), HELD: held_calls(said)}.items():
                truth[name] += n
        made.append((folder, truth))
        done |= session.done
    together = directory / "together"
    (together / "sessions").mkdir(parents=True)
    for folder, _ in made:
        for path in (folder / "sessions").glob("*.jsonl"):
            shutil.copy2(path, together / "sessions" / path.name)
    truth = {name: sum(found[name] for _, found in made) for name in (*TOOLS, HELD)}
    return [*made, (together, truth)], done


def without_the_difference(directory: Path) -> dict:
    """What the report says of the index of `directory` when no session counts as whole."""
    path = directory / "without.db"
    shutil.copy2(directory / "index.db", path)
    connection = sqlite3.connect(path)
    connection.execute("UPDATE sessions SET guard_whole = 0")
    connection.commit()
    connection.close()
    return of(path)[0]["guard"]["never_confirmed"]


def bounded(folder: Path, truth: dict[str, int]) -> tuple[int, int, int, int]:
    """Assert the bound for a folder; what the report says, the truth in all, and how many calls
    lower the upper end is than without the difference of held and confirmed calls."""
    held, never, not_known = stated(folder)
    whole = sum(truth[name] for name in TOOLS)
    assert held == truth[HELD], folder.name
    assert never <= whole <= never + not_known, folder.name
    for name, row in rows(folder).items():
        assert row <= truth[name], (folder.name, name)
    wide = without_the_difference(folder)
    assert (wide["held"], wide["never_confirmed"]) == (held, never), folder.name
    assert {row["tool"]: row["never_confirmed"] for row in wide["tools"]} == rows(folder)
    tighter = wide.get("confirmation_not_known", 0) - not_known
    assert tighter >= 0, folder.name
    return never, not_known, whole, tighter


@pytest.mark.parametrize("seed", SEEDS)
def test_never_confirmed_is_at_most_the_truth_and_with_not_known_at_least_it(tmp_path, seed):
    for folder, truth in seeded(tmp_path, seed)[0]:
        bounded(folder, truth)


REACHED = {
    "lost held",
    "lost confirmed",
    "lost refused",
    "both",
    "bound below the truth",
    "exact with some not known",
    "str first",
    "no end",
    "used",
    "other_arguments",
    "held again",
    "http",
    "two recordings",
    *OFF,
    "tighter and still a range",
    "closed",
    "closed above zero",
}


def test_the_random_sessions_reach_the_cases_that_matter(tmp_path):
    """Across the seeds some reports say a call was never confirmed and leave others not known,
    and some leave calls not known that were in truth never confirmed; and the sessions hold
    each kind of line and end the random steps make."""
    seen = set()
    for seed in SEEDS:
        folders, done = seeded(tmp_path / str(seed), seed)
        seen |= done
        for folder, truth in folders:
            never, not_known, whole, tighter = bounded(folder, truth)
            if tighter:
                seen.add("tighter and still a range" if not_known else "closed")
                if never and not not_known:
                    seen.add("closed above zero")
            if never and not_known:
                seen.add("both")
            if never < whole:
                seen.add("bound below the truth")
            if never == whole and not_known:
                seen.add("exact with some not known")
        if seen == REACHED:
            break
    assert seen == REACHED


# The fixed examples


def test_five_held_and_a_sixth_confirmed_on_a_line_not_recorded_as_a_request(tmp_path):
    made = Made(tmp_path, 1)
    for number in range(1, 7):
        made.hold("delete_ticket", {"ticket_id": number}, "plain")
    made.confirm(5, "id")
    made.close()
    assert never_confirmed(made.said) == {"delete_ticket": 5, "post_tickets": 0}
    assert stated(tmp_path) == (6, 5, 0)


def test_one_confirmation_outside_settles_at_most_the_largest_group_of_each_tool(tmp_path):
    """Three held calls of ticket 1, one of ticket 2 and one of ticket 3, then the call of ticket
    3 confirmed on a line not recorded as a request. That line can have settled the calls of one
    ticket, at most the three of ticket 1, so at least two were never confirmed; it used up one
    held call, so at most four were, as in truth."""
    made = Made(tmp_path, 1)
    for number in (1, 1, 1, 2, 3):
        made.hold("delete_ticket", {"ticket_id": number}, "plain")
    made.confirm(4, "id")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 4
    assert stated(tmp_path) == (5, 2, 2)


def test_a_call_held_outside_with_no_confirmation_in_its_session_is_never_confirmed(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", {"ticket_id": 1}, "id")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 1
    assert stated(tmp_path) == (1, 1, 0)


def test_a_call_held_outside_beside_a_confirmed_row_is_not_known(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", {"ticket_id": 1}, "id")
    made.hold("delete_ticket", {"ticket_id": 1}, "plain")
    made.confirm(1, "plain")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 0
    assert stated(tmp_path) == (2, 0, 1)


def test_a_confirmation_outside_of_one_tool_leaves_the_rows_of_another_tool_open(tmp_path):
    """One held call of `post_tickets`, three held calls of one ticket of `delete_ticket`, then
    the call of `post_tickets` confirmed on a line not recorded as a request. That line can have
    settled the three calls of `delete_ticket`, so no row says a call was never confirmed. It used
    up one of the four held calls."""
    made = Made(tmp_path, 1)
    made.hold("post_tickets", {"ticket_id": 1}, "plain")
    for _ in range(3):
        made.hold("delete_ticket", {"ticket_id": 2}, "plain")
    made.confirm(0, "id")
    made.close()
    assert never_confirmed(made.said) == {"delete_ticket": 3, "post_tickets": 0}
    assert stated(tmp_path) == (4, 0, 3)
    assert make_report(tmp_path).data["guard"]["never_confirmed"]["tools"] == []


def test_a_confirmed_row_of_another_session_leaves_a_call_held_outside_never_confirmed(tmp_path):
    one = Made(tmp_path, 1)
    one.hold("delete_ticket", {"ticket_id": 1}, "id")
    one.close()
    two = Made(tmp_path, 2)
    two.hold("delete_ticket", {"ticket_id": 1}, "id")
    two.hold("delete_ticket", {"ticket_id": 1}, "plain")
    two.confirm(1, "plain")
    two.close()
    # Session 2's call held outside may have been settled by its confirmed row; session 1's call
    # held outside has no confirmed call in its session.
    assert stated(tmp_path) == (3, 1, 1)


def test_five_held_and_a_sixth_confirmed_in_a_lost_message(tmp_path):
    """The lost confirmed call is told by its word. The session is closed, lost nothing without a
    word, and its counts are complete: no confirmation can be off the record, the report does not
    say that one may be, and six held less one confirmed is the exact count."""
    made = Made(tmp_path, 1)
    for number in range(1, 7):
        made.hold("delete_ticket", {"ticket_id": number}, "plain")
    made.confirm(5, "lost")
    made.close()
    assert never_confirmed(made.said) == {"delete_ticket": 5, "post_tickets": 0}
    assert stated(tmp_path) == (6, 5, 0)
    data = make_report(tmp_path).data
    never = data["guard"]["never_confirmed"]
    flags = ("lost_may_confirm", "unsaid_may_confirm", "open_may_confirm")
    assert not any(flag in never for flag in flags)
    text = " ".join(render_text(data).split())
    for key in ("guard_maybe", "guard_maybe_unsaid", "guard_maybe_open"):
        assert " ".join(SENTENCES[key].split()) not in text
    assert "may have been confirmed" not in text


def test_a_lost_held_call_with_no_confirmation_in_its_session_is_never_confirmed(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", {"ticket_id": 1}, "lost")
    made.hold("post_tickets", {"ticket_id": 2}, "id")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 2
    assert stated(tmp_path) == (2, 2, 0)


def test_a_lost_held_call_confirmed_in_a_lost_message_is_settled(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", {"ticket_id": 1}, "lost")
    made.confirm(0, "lost")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 0
    assert stated(tmp_path) == (1, 0, 0)
