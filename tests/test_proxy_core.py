"""The relay core driven in-process over pipes: recorder failures, line splitting, timings."""

import json
import os
import sys
import threading
from pathlib import Path

from proxy_support import UPSTREAM, assert_dead, drive_full, read_pid

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import OVERSIZE, LineSplitter, Timings, relay_stdio
from vetlayer.record import Recorder

FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=0.5)


def argv(mode: str) -> list[str]:
    return [sys.executable, str(UPSTREAM), mode]


def drive(mode: str, data: bytes, directory: Path, timings: Timings = FAST, **options):
    """`relay_stdio` over pipes: the outcome and what the client received."""
    driven = drive_full(relay_stdio, argv(mode), data, directory, timings, **options)
    return driven.outcome, driven.out


def events_of(directory: Path) -> list[dict]:
    (path,) = (directory / "sessions").glob("*.jsonl")
    return [json.loads(line) for line in path.read_bytes().splitlines()]


MESSAGES = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n' * 20 + b"not json\n"
BIG = b"x" * (3 * 1024 * 1024) + b"\n"


# Line splitting


def test_splitter_joins_a_line_across_chunks():
    splitter = LineSplitter(cap=100)
    assert splitter.feed(b"ab") == []
    assert splitter.feed(b"c\nde") == [b"abc"]
    assert splitter.feed(b"f\n\ng") == [b"def", b""]
    assert splitter.flush() == [b"g"]
    assert splitter.flush() == []


def test_splitter_reports_an_oversize_line_once_and_holds_at_most_the_cap():
    splitter = LineSplitter(cap=10)
    assert splitter.feed(b"x" * 8) == []
    assert splitter.feed(b"x" * 8) == []
    assert len(splitter.buffered) <= 10
    assert splitter.feed(b"x" * 50) == []
    assert splitter.feed(b"yy\nok\n") == [OVERSIZE, b"ok"]
    assert len(splitter.buffered) <= 10


def test_splitter_line_of_exactly_the_cap_is_kept_and_one_more_is_not():
    splitter = LineSplitter(cap=4)
    assert splitter.feed(b"abcd\n") == [b"abcd"]
    assert splitter.feed(b"abcde\n") == [OVERSIZE]


def test_splitter_oversize_line_inside_one_chunk():
    splitter = LineSplitter(cap=4)
    assert splitter.feed(b"abcdefgh\nok\n") == [OVERSIZE, b"ok"]


def test_splitter_resync_skips_the_rest_of_the_broken_line():
    splitter = LineSplitter(cap=100)
    splitter.feed(b"par")
    splitter.resync()
    assert splitter.feed(b"tial\nwhole\n") == [b"whole"]


def test_splitter_resync_at_a_line_start_keeps_the_next_line():
    splitter = LineSplitter(cap=100)
    splitter.feed(b"par")
    splitter.resync(at_boundary=True)
    assert splitter.feed(b"whole\n") == [b"whole"]


# What is recorded


def test_lines_are_recorded_and_non_json_lines_become_other_events(tmp_path):
    outcome, out = drive("echo", MESSAGES, tmp_path)
    assert out == MESSAGES
    assert outcome.code == 0
    events = events_of(tmp_path)
    kinds = [event["kind"] for event in events]
    assert kinds[0] == "session_start"
    assert kinds[-1] == "session_end"
    assert kinds.count("request") == 40
    assert kinds.count("other") == 2
    assert {event.get("from") for event in events if event["kind"] == "other"} == {
        "client",
        "server",
    }
    assert events[-1]["reason"] == "close"


def test_a_line_over_the_cap_is_recorded_as_other_and_relayed_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 1000)
    data = b"y" * 5000 + b"\n" + MESSAGES
    outcome, out = drive("echo", data, tmp_path)
    assert out == data
    kinds = [event["kind"] for event in events_of(tmp_path)]
    assert kinds.count("other") == 4
    assert kinds.count("request") == 40


def test_the_last_line_without_a_newline_is_recorded(tmp_path):
    drive("echo", b'{"jsonrpc":"2.0","id":5,"method":"ping"}', tmp_path)
    assert [e["kind"] for e in events_of(tmp_path)].count("request") == 2


def test_the_recorder_is_closed_exactly_once(tmp_path, monkeypatch):
    calls = []
    original = Recorder.close
    monkeypatch.setattr(
        Recorder,
        "close",
        lambda self, reason="close": (calls.append(reason), original(self, reason))[1],
    )
    drive("echo", MESSAGES, tmp_path)
    assert calls == ["close"]


# A recorder that fails never breaks the relay


def test_f_a_recorder_that_raises_on_every_message(tmp_path, monkeypatch, capfd):
    def boom(self, sender, message):
        raise RuntimeError("zq-recorder-failure-text")

    monkeypatch.setattr(Recorder, "message", boom)
    data = MESSAGES + BIG
    outcome, out = drive("echo", data, tmp_path)
    assert out == data
    assert outcome.code == 0
    assert outcome.failures > 0
    captured = capfd.readouterr()
    assert "zq-recorder-failure-text" not in captured.err
    assert captured.err == ""
    assert events_of(tmp_path)[-1]["kind"] == "session_end"


def test_f_a_recorder_that_blocks_forever_drops_events_and_the_relay_finishes(
    tmp_path, monkeypatch
):
    release = threading.Event()
    monkeypatch.setattr(Recorder, "message", lambda self, sender, message: release.wait(60))
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 4)
    data = BIG * 3
    try:
        outcome, out = drive("echo", data, tmp_path)
    finally:
        release.set()
    assert out == data
    assert outcome.code == 0
    assert outcome.dropped > 0


def test_f_a_recorder_that_cannot_be_made_still_relays(tmp_path, capfd):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file")
    outcome, out = drive("echo", MESSAGES, blocker)
    assert out == MESSAGES
    assert capfd.readouterr().err == (
        "vetlayer proxy: recording is off: the session directory cannot be used.\n"
    )


# Timings


def test_d_a_child_that_ignores_eof_and_sigterm_is_killed_once_the_client_is_gone(tmp_path):
    pid_file = tmp_path / "pid"
    outcome, out = drive(
        "stubborn", b"", tmp_path / "d", pid_file=pid_file, close_reader_after=b"ready\n"
    )
    assert out == b"ready\n"
    assert outcome.code == 128 + 9
    assert_dead(read_pid(pid_file))
    assert events_of(tmp_path / "d")[-1]["reason"] == "timeout"


def test_d_a_child_that_ends_at_eof_gives_its_own_code(tmp_path):
    outcome, _ = drive("silent", b"x\n", tmp_path)
    assert outcome.code == 0


def test_the_default_timings_are_the_stated_ones():
    assert Timings() == Timings(grace=5.0, kill_after=2.0, drain=2.0, recorder=3.0)
    assert stdio.MAX_LINE == 16 * 1024 * 1024


def test_diagnostics_are_fixed_sentences():
    for sentence in stdio.DIAGNOSTICS.values():
        assert sentence.startswith("vetlayer proxy: ")
        assert sentence.endswith(".")


def test_d_a_child_that_closes_stdout_and_lingers_is_ended_while_the_client_is_connected(
    tmp_path, monkeypatch
):
    pid_file = tmp_path / "pid"
    outcome, out = drive("lingers", b"", tmp_path / "d", eof=False, pid_file=pid_file)
    assert out == b""
    assert outcome.code == 128 + 15
    assert_dead(read_pid(pid_file))
    assert events_of(tmp_path / "d")[-1]["reason"] == "timeout"


def test_d_a_child_that_exits_by_itself_gives_its_code_while_the_client_is_connected(tmp_path):
    outcome, out = drive("exit3", b"", tmp_path, eof=False)
    assert out == b"bye\n"
    assert outcome.code == 3


def test_a_write_that_takes_only_part_of_the_data_is_repeated(tmp_path, monkeypatch):
    real = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: real(fd, bytes(data[:5])))
    outcome, out = drive("echo", MESSAGES, tmp_path)
    assert out == MESSAGES
    assert outcome.code == 0
