"""The index's modification time is the time its build began."""

import os
import time

from index_sessions import main_session

import vetlayer.index as index_module
from vetlayer.index import reindex


def test_a_line_appended_during_the_build_is_newer_than_the_index(tmp_path, monkeypatch):
    session = main_session(tmp_path)
    real_insert = index_module._insert_tools

    def append_then_insert(connection, tools):
        with session.recorder.path.open("a") as handle:
            handle.write('{"kind":"other","late":true}\n')
        return real_insert(connection, tools)

    monkeypatch.setattr(index_module, "_insert_tools", append_then_insert)
    reindex(tmp_path)
    appended = session.recorder.path.stat().st_mtime_ns
    assert (tmp_path / "index.db").stat().st_mtime_ns <= appended


def test_the_index_time_is_when_the_build_began(tmp_path, monkeypatch):
    main_session(tmp_path)
    begun = 1_700_000_000_123_456_789
    clock = iter([begun, begun + 10**12, begun + 2 * 10**12])
    monkeypatch.setattr(time, "time_ns", lambda: next(clock))
    reindex(tmp_path)
    info = (tmp_path / "index.db").stat()
    assert info.st_mtime_ns == begun and info.st_atime_ns == begun


def test_the_time_is_taken_before_the_directory_is_listed(tmp_path, monkeypatch):
    main_session(tmp_path)
    order: list[str] = []
    real_scan = index_module._session_files
    monkeypatch.setattr(time, "time_ns", lambda: order.append("clock") or 5_000_000_000)
    monkeypatch.setattr(
        index_module,
        "_session_files",
        lambda directory: order.append("scan") or real_scan(directory),
    )
    reindex(tmp_path)
    assert order[:2] == ["clock", "scan"]
    assert os.stat(tmp_path / "index.db").st_mtime_ns == 5_000_000_000
