"""The report's count of held calls never confirmed is a lower bound that the recording proves, and
with the held calls whose confirmation is not known it covers every call never confirmed.

By the report's definition a held call is confirmed when a later call of its session, of the same
tool with the same arguments, was confirmed. A call the recorder could not write as a request has
no tool and no arguments in the recording, so the report cannot always tell. Random sessions are
made through the real `Guard` and a real `Recorder`: calls of a few tools and arguments held,
held again, confirmed by each route and plainly, and never confirmed. The truth is worked out
from what the guard decided, with every call's tool and arguments known, and the report must say
no more than it: never confirmed <= truth <= never confirmed + not known.
"""

import json
import random
from pathlib import Path

import pytest
from test_guard import Tokens, make
from test_report_guard import guarded

from vetlayer.report import make_report

TOOLS = ("delete_ticket", "post_tickets")
ROUTES = ("plain", "id", "meta")  # how a line is written: as a request, or as an `other` event
META = {"_Meta": {}}  # a look-alike of `_meta`: the recorder writes the call as an `other` event
SEEDS = range(60)


def tools_call(name: str, arguments: dict, request_id: object, route: str) -> dict:
    params = {"name": name, "arguments": arguments, **(META if route == "meta" else {})}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}


class Made:
    """One session of calls decided by a guard and handed to a recorder, as the stdio proxy hands
    them; `said` is every held and confirmed call in order, with its tool and arguments."""

    def __init__(self, directory: Path, number: int) -> None:
        self.tokens = Tokens()
        self.guard = make(tokens=self.tokens)
        self.session = guarded(directory, number)
        self.ids = iter(range(10, 10_000))
        self.issued = 0
        self.open: list[tuple[int, str, dict, str]] = []  # token, tool, arguments, route
        self.said: list[tuple[str, str, str]] = []
        self.line({"jsonrpc": "2.0", "id": 1, "method": "ping"}, "forward")

    def line(self, message: dict, kind: str) -> object:
        decision = self.guard.decide(message)
        assert decision.kind == kind or decision.guard == kind, decision
        told = {} if decision.guard is None else {"guard": decision.guard}
        self.session.recorder.message("client", message, **told)
        return decision

    def request_id(self, route: str) -> object:
        number = next(self.ids)
        return f"s{number}" if route == "id" else number  # a str after an int is an `other` event

    def hold(self, name: str, arguments: dict, route: str) -> None:
        self.line(tools_call(name, arguments, self.request_id(route), route), "held")
        self.open.append((self.issued, name, arguments, route))
        self.issued += 1
        self.said.append(("held", name, json.dumps(arguments, sort_keys=True)))

    def confirm(self, place: int, route: str) -> None:
        """Confirm an open proposal. A route by params goes on both lines of a call, as the guard
        refuses a confirmation whose params differ; a route by the id can go on either."""
        token, name, arguments, held_route = self.open.pop(place)
        route = "meta" if held_route == "meta" else route if route != "meta" else "plain"
        message = tools_call(
            name,
            {**arguments, "confirm_token": self.tokens.token(token)},
            self.request_id(route),
            route,
        )
        self.line(message, "confirmed")
        self.said.append(("confirmed", name, json.dumps(arguments, sort_keys=True)))

    def close(self) -> None:
        self.session.close(guard_passed_on=self.guard.forwarded_calls)


def never_confirmed(said: list[tuple[str, str, str]]) -> int:
    """By the report's definition: the held calls with no later confirmed call of the same tool
    and the same arguments."""
    return sum(
        1
        for place, (word, name, arguments) in enumerate(said)
        if word == "held" and ("confirmed", name, arguments) not in said[place + 1 :]
    )


def random_session(directory: Path, number: int, chance: random.Random) -> int:
    """A random session; how many of its held calls were never confirmed."""
    made = Made(directory, number)
    for _ in range(chance.randint(1, 9)):
        if made.open and chance.random() < 0.4:
            made.confirm(chance.randrange(len(made.open)), chance.choice(ROUTES))
        else:
            arguments = {"ticket_id": chance.randint(1, 3)}
            made.hold(chance.choice(TOOLS), arguments, chance.choice(ROUTES))
    made.close()
    return never_confirmed(made.said)


def stated(directory: Path) -> tuple[int, int, int]:
    never = make_report(directory).data["guard"]["never_confirmed"]
    return never["held"], never["never_confirmed"], never.get("confirmation_not_known", 0)


@pytest.mark.parametrize("seed", SEEDS)
def test_never_confirmed_is_at_most_the_truth_and_with_not_known_at_least_it(tmp_path, seed):
    chance = random.Random(seed)
    truth = sum(random_session(tmp_path, number, chance) for number in range(1, 4))
    _, never, not_known = stated(tmp_path)
    assert never <= truth <= never + not_known


def test_the_random_sessions_reach_the_cases_that_matter(tmp_path):
    """Across the seeds some reports say a call was never confirmed and leave others not known,
    and some leave calls not known that were in truth never confirmed."""
    seen = set()
    for seed in SEEDS:
        chance = random.Random(seed)
        directory = tmp_path / str(seed)
        truth = sum(random_session(directory, number, chance) for number in range(1, 4))
        _, never, not_known = stated(directory)
        if never and not_known:
            seen.add("both")
        if never < truth:
            seen.add("bound below the truth")
        if never == truth and not_known:
            seen.add("exact with some not known")
    assert seen == {"both", "bound below the truth", "exact with some not known"}


# The fixed examples


def test_five_held_and_a_sixth_confirmed_on_a_line_not_recorded_as_a_request(tmp_path):
    made = Made(tmp_path, 1)
    for number in range(1, 7):
        made.hold("delete_ticket", {"ticket_id": number}, "plain")
    made.confirm(5, "id")
    made.close()
    assert never_confirmed(made.said) == 5
    assert stated(tmp_path) == (6, 5, 1)


def test_one_confirmation_outside_settles_at_most_the_largest_group_of_each_tool(tmp_path):
    """Three held calls of ticket 1, one of ticket 2 and one of ticket 3, then the call of ticket
    3 confirmed on a line not recorded as a request. That line can have settled the calls of one
    ticket, at most the three of ticket 1, so at least two were never confirmed; in truth four
    were."""
    made = Made(tmp_path, 1)
    for number in (1, 1, 1, 2, 3):
        made.hold("delete_ticket", {"ticket_id": number}, "plain")
    made.confirm(4, "id")
    made.close()
    assert never_confirmed(made.said) == 4
    assert stated(tmp_path) == (5, 2, 3)


def test_a_call_held_outside_with_no_confirmation_in_its_session_is_never_confirmed(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", {"ticket_id": 1}, "id")
    made.close()
    assert never_confirmed(made.said) == 1
    assert stated(tmp_path) == (1, 1, 0)


def test_a_call_held_outside_beside_a_confirmed_row_is_not_known(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", {"ticket_id": 1}, "id")
    made.hold("delete_ticket", {"ticket_id": 1}, "plain")
    made.confirm(1, "plain")
    made.close()
    assert never_confirmed(made.said) == 0
    assert stated(tmp_path) == (2, 0, 1)
