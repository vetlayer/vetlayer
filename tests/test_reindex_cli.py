"""`vetlayer reindex`: what it prints, its exit codes, and that it is hidden."""

import json
import os
import re

import pytest
from index_sessions import main_session, table
from recording import Session
from test_cli import invoke, run, script

import vetlayer.index as index_module

PLANTED = "plantedmark7782"
MAIN_OUTPUT = (
    "sessions indexed: 1\nfiles skipped: 0\nlines skipped: 0\ncalls: 7\ndistinct tools: 7\n"
)


def test_the_counts_of_a_session_are_printed(tmp_path):
    main_session(tmp_path)
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 0
    assert result.stdout == MAIN_OUTPUT
    assert result.stderr == ""
    assert (tmp_path / "index.db").is_file()


def test_the_default_directory_is_dot_vetlayer_here(tmp_path, monkeypatch):
    main_session(tmp_path / ".vetlayer")
    monkeypatch.chdir(tmp_path)
    result = invoke("reindex")
    assert result.exit_code == 0 and result.stdout == MAIN_OUTPUT
    assert (tmp_path / ".vetlayer" / "index.db").is_file()


def test_skipped_files_and_lines_are_counted_and_the_exit_is_still_zero(tmp_path):
    main_session(tmp_path)
    (tmp_path / "sessions" / "s_empty.jsonl").write_bytes(b"")
    (tmp_path / "sessions" / "s_json.jsonl").write_text("[1]\n")
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 0
    assert "files skipped: 2\n" in result.stdout
    assert "sessions indexed: 1\n" in result.stdout


def test_a_directory_with_no_sessions_is_an_empty_index(tmp_path):
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 0
    assert result.stdout.startswith("sessions indexed: 0\n")


def test_a_missing_directory_exits_two_with_a_fixed_sentence(tmp_path):
    result = invoke("reindex", "--dir", str(tmp_path / "nowhere"))
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr == "vetlayer: the directory does not exist or cannot be read\n"


def test_a_build_that_fails_exits_two_without_a_traceback(tmp_path, monkeypatch):
    main_session(tmp_path)

    def broken(connection, session):
        raise OSError("disk is gone")

    monkeypatch.setattr(index_module, "_insert_session", broken)
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 2
    assert result.stderr == "vetlayer: the index cannot be written there\n"
    assert "Traceback" not in result.stdout + result.stderr
    assert not (tmp_path / "index.db").exists()


def test_files_over_the_cap_say_so(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_FILES", 1)
    for name in ("s_a", "s_b"):
        (tmp_path / "sessions").mkdir(exist_ok=True)
        (tmp_path / "sessions" / f"{name}.jsonl").write_bytes(b"")
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 0
    assert result.stderr == "vetlayer: too many session files; the rest were skipped\n"
    assert "files skipped: 2\n" in result.stdout


def test_nothing_from_a_file_is_printed(tmp_path):
    session = Session(tmp_path)
    session.list_tools([{"name": f"tool_{PLANTED}", "description": "", "inputSchema": {}}])
    session.call(f"tool_{PLANTED}")
    session.close()
    sessions = tmp_path / "sessions"
    events = [json.loads(line) for line in session.raw().decode().splitlines()]
    events[2]["tool"] = f"x{PLANTED}'); DROP TABLE calls; --"
    session.recorder.path.write_text(
        "".join(json.dumps(event) + "\n" for event in events) + f"{PLANTED} garbage line\n"
    )
    (sessions / f"s_{PLANTED}.jsonl").write_text(f'{{"kind":"{PLANTED}"}}\n{PLANTED}\n')
    (sessions / f"s_bad_{PLANTED}.jsonl").write_bytes(PLANTED.encode() * 20_000)
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 0
    assert PLANTED not in result.stdout + result.stderr
    assert PLANTED in json.dumps(table(tmp_path / "index.db", "calls"))


def test_the_command_is_hidden_but_has_help():
    top = invoke("--help")
    assert top.exit_code == 0
    assert "reindex" not in top.stdout
    sub = invoke("reindex", "--help")
    assert sub.exit_code == 0
    assert "--dir" in sub.stdout
    assert "Rebuild" in sub.stdout


def test_a_real_process_builds_the_index(tmp_path):
    main_session(tmp_path)
    done = run(script(), "reindex", "--dir", str(tmp_path))
    assert done.returncode == 0 and done.stdout == MAIN_OUTPUT and done.stderr == ""
    assert re.fullmatch(r"(\w[\w ]*: \d+\n)+", done.stdout)


def test_a_directory_that_cannot_be_examined_exits_two_and_shows_no_path(tmp_path):
    result = invoke("reindex", "--dir", str(tmp_path / ("secretname" * 400)))
    assert result.exit_code == 2
    assert result.stderr == "vetlayer: the directory does not exist or cannot be read\n"
    assert "secretname" not in result.stdout + result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root can search any directory")
def test_a_directory_under_an_unsearchable_parent_exits_two(tmp_path):
    locked = tmp_path / "locked"
    (locked / "inner").mkdir(parents=True)
    locked.chmod(0)
    try:
        result = invoke("reindex", "--dir", str(locked / "inner" / "secretname"))
    finally:
        locked.chmod(0o700)
    assert result.exit_code == 2
    assert result.stderr == "vetlayer: the directory does not exist or cannot be read\n"
    assert "secretname" not in result.stdout + result.stderr


def test_an_unexpected_failure_of_the_build_exits_two_without_a_traceback(tmp_path, monkeypatch):
    main_session(tmp_path)

    def broken(connection, session):
        raise RuntimeError(PLANTED)

    monkeypatch.setattr(index_module, "_insert_session", broken)
    result = invoke("reindex", "--dir", str(tmp_path))
    assert result.exit_code == 2
    assert result.stderr == "vetlayer: the index could not be built\n"
    assert PLANTED not in result.stdout + result.stderr
