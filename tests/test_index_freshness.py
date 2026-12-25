"""The index's modification time is the time its build began."""

import time

import pytest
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


LEAD_NS = 50_000_000  # a process clock that runs 50 ms ahead of the file system's


def ahead_clock(monkeypatch):
    real = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real() + LEAD_NS)


def temporaries(directory):
    return sorted(path.name for path in directory.glob(".index-*.tmp"))


def test_the_index_time_is_the_file_systems_time_when_the_build_began(tmp_path, monkeypatch):
    main_session(tmp_path)
    seen = []
    real_scan = index_module._session_files

    def scan(directory):
        seen.extend(path.stat().st_mtime_ns for path in directory.glob(".index-*.tmp"))
        return real_scan(directory)

    monkeypatch.setattr(index_module, "_session_files", scan)
    monkeypatch.setattr(time, "time_ns", lambda: 1_700_000_000_123_456_789)
    reindex(tmp_path)
    info = (tmp_path / "index.db").stat()
    assert len(seen) == 1
    assert info.st_mtime_ns == seen[0] and info.st_atime_ns == seen[0]


def test_the_temporary_file_exists_before_the_directory_is_listed(tmp_path, monkeypatch):
    main_session(tmp_path)
    order: list[object] = []
    real_scan = index_module._session_files

    def scan(directory):
        order.append(temporaries(directory))
        return real_scan(directory)

    monkeypatch.setattr(index_module, "_session_files", scan)
    reindex(tmp_path)
    assert len(order) == 1 and len(order[0]) == 1


def test_a_file_created_during_the_build_is_never_older_than_the_index(tmp_path, monkeypatch):
    main_session(tmp_path)
    ahead_clock(monkeypatch)
    real_merge = index_module._merge
    late = tmp_path / "late.txt"

    def create_late(merged, session):
        monkeypatch.setattr(index_module, "_merge", real_merge)
        late.write_text("x")
        return real_merge(merged, session)

    monkeypatch.setattr(index_module, "_merge", create_late)
    reindex(tmp_path)
    assert (tmp_path / "index.db").stat().st_mtime_ns <= late.stat().st_mtime_ns


def test_the_stamp_does_not_use_the_process_clock(tmp_path, monkeypatch):
    main_session(tmp_path)

    def refuse():
        raise AssertionError("the process clock was read")

    monkeypatch.setattr(time, "time_ns", refuse)
    reindex(tmp_path)
    assert (tmp_path / "index.db").is_file()


def test_a_listing_that_fails_after_the_temporary_file_exists_leaves_nothing(tmp_path, monkeypatch):
    main_session(tmp_path)
    reindex(tmp_path)
    path = tmp_path / "index.db"
    before, inode = path.read_bytes(), path.stat().st_ino
    seen = []

    def failing(directory):
        seen.append(temporaries(directory))
        raise OSError("gone")

    monkeypatch.setattr(index_module, "_session_files", failing)
    with pytest.raises(index_module.ReindexError) as caught:
        reindex(tmp_path)
    assert seen and len(seen[0]) == 1
    assert str(caught.value) == index_module.CANNOT_READ
    assert temporaries(tmp_path) == []
    assert path.read_bytes() == before and path.stat().st_ino == inode
