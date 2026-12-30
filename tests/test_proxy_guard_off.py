"""Without a guard the relay is the one it is without this module's guarded half; and a guard
that cannot be made starts nothing."""

import inspect
import os

import pytest
from guard_proxy_support import config
from proxy_support import argv_for, drive_full, kill_pid_file

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import GuardCounts, Outcome, Timings, relay_stdio

FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=5.0)
# Lines a guard would drop, hold or refuse.
DATA = (
    b"this is not json\n"
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"delete_ticket"}}\n'
    b'{"jsonrpc":"2.0","id":1,"id":2,"method":"Tools/Call"}\n' + b"x" * 200_000 + b"\nno newline"
)


def forbidden(*args, **kwargs):
    raise AssertionError("the guard was touched in a session without one")


def test_without_a_guard_nothing_of_the_guard_is_made_or_asked(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(stdio, "_GuardedRelay", forbidden)
    monkeypatch.setattr(stdio, "Guard", forbidden)
    monkeypatch.setattr(stdio, "serialize", forbidden)
    monkeypatch.setattr(stdio, "_own_line", forbidden)
    for options in ({}, {"guard": None}, {"guard": None, "clock": forbidden}):
        driven = drive_full(
            lambda *args, options=options, **kwargs: relay_stdio(*args, **options, **kwargs),
            argv_for("echo"),
            DATA,
            tmp_path / f"d{len(options)}",
            FAST,
        )
        assert driven.out == DATA
        assert driven.outcome == Outcome(0)
        assert driven.outcome.guard is None
    assert capfd.readouterr().err == ""


def test_an_outcome_without_a_guard_is_equal_to_one_made_without_the_field():
    assert Outcome(0) == Outcome(0, 0, 0, None)
    assert Outcome(3, 1, 2).guard is None
    assert Outcome(0) != Outcome(0, guard=GuardCounts())
    assert GuardCounts() == GuardCounts(0, 0, 0, 0, 0, 0, 0)


def test_the_unguarded_relay_knows_nothing_of_the_guard():
    """The relay without a guard is a class of its own; the guarded one replaces both pumps
    and the recorder's worker, makes the recorder itself, leaves blank lines out of the count of
    lines that were not recorded, catches a fault of the queue, gives the closing event the
    guard's count of calls passed on, and changes nothing else of a session."""
    source = inspect.getsource(stdio._Relay)
    for word in ("guard", "Guard", "decide", "serialize"):
        assert word not in source, word
    own = {name for name, value in vars(stdio._GuardedRelay).items() if inspect.isfunction(value)}
    assert own & set(vars(stdio._Relay)) == {
        "__init__",
        "run",
        "_session",
        "_pump_in",
        "_pump_out",
        "_work",
        "lines_not_recorded",
        "_record",
        "_note_upstream_stdin_closed",
        "_closing",
    }
    assert stdio._GuardedRelay.__bases__ == (stdio._Relay,)


def test_the_guard_and_its_clock_are_keyword_arguments_and_the_guard_is_off_by_default():
    parameters = inspect.signature(relay_stdio).parameters
    assert list(parameters)[-2:] == ["guard", "clock"]
    assert parameters["guard"].default is None
    assert parameters["guard"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["clock"].kind is inspect.Parameter.KEYWORD_ONLY


@pytest.mark.parametrize(
    "guard", ["delete_ticket", {"tools": ["delete_ticket"]}, False, 0, object()]
)
def test_a_guard_that_cannot_be_made_starts_nothing(tmp_path, capfd, guard):
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    pid_file = tmp_path / "pid"
    os.environ["PROXY_PID_FILE"] = str(pid_file)
    # The client's input is at its end, so a session that starts all the same ends by itself.
    os.close(in_w)
    try:
        outcome = relay_stdio(argv_for("echo"), in_r, out_w, tmp_path / "d", guard=guard)
    finally:
        os.environ.pop("PROXY_PID_FILE", None)
        kill_pid_file(pid_file)
        for descriptor in (in_r, out_r, out_w):
            os.close(descriptor)
    assert outcome == Outcome(1, guard=GuardCounts())
    assert capfd.readouterr().err == stdio.DIAGNOSTICS["internal"] + "\n"
    assert not pid_file.exists()
    assert not (tmp_path / "d").exists()


def test_with_a_guard_a_descriptor_that_is_not_open_is_refused_before_anything_starts(
    tmp_path, capfd
):
    out_r, out_w = os.pipe()
    closed = os.open(os.devnull, os.O_RDONLY)
    os.close(closed)
    try:
        outcome = relay_stdio(argv_for("echo"), closed, out_w, tmp_path / "d", guard=config())
    finally:
        os.close(out_r)
        os.close(out_w)
    assert outcome == Outcome(2, guard=GuardCounts())
    assert capfd.readouterr().err == stdio.DIAGNOSTICS["streams_closed"] + "\n"
    assert not (tmp_path / "d").exists()


def test_with_a_guard_a_command_that_cannot_be_started_gives_its_code(tmp_path, capfd):
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    try:
        outcome = relay_stdio(
            ["/nonexistent/vl-prog-zq"], in_r, out_w, tmp_path / "d", guard=config()
        )
    finally:
        for descriptor in (in_r, in_w, out_r, out_w):
            os.close(descriptor)
    assert outcome == Outcome(127, guard=GuardCounts())
    assert capfd.readouterr().err == stdio.DIAGNOSTICS["not_found"] + "\n"
