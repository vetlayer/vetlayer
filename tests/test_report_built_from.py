"""`vetlayer report`, `lint --from-recording` and `playbook test --dir` read the session files
that are in the folder, whatever their times: an index whose `built_from` row does not match the
folder is rebuilt once, and an index that matches is not rebuilt."""

import os
import shutil
from pathlib import Path

import pytest
from report_sessions import day, run, started
from test_cli import invoke

import vetlayer.report as report_module
from vetlayer.index import CANNOT_READ, UNUSABLE, reindex
from vetlayer.report import NO_SESSION, files_left_out_line

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP = ROOT / "tests" / "fixtures" / "bikeshop.json"
PLAYBOOK = ROOT / "examples" / "bikeshop" / "playbooks" / "triage-a-ticket.md"


def report(directory):
    return invoke("report", "--dir", str(directory))


def lint(directory):
    return invoke(
        "lint", "--from-recording", str(directory), "--max-calls", "1", "--max-result-bytes", "1"
    )


def playbook(directory):
    return invoke(
        "playbook", "test", str(PLAYBOOK), "--file", str(BIKESHOP), "--dir", str(directory)
    )


each_command = pytest.mark.parametrize(
    "command", [report, lint, playbook], ids=["report", "lint", "playbook"]
)


def shown(command, directory):
    """Exit code, stdout and stderr, with the folder's own path made neutral."""
    result = command(directory)
    folder = str((directory / "sessions").resolve())
    return result.exit_code, result.stdout.replace(folder, "<folder>"), result.stderr


def fresh(command, directory, tmp_path):
    """What the command says of the same session files in a folder that has never been indexed."""
    other = tmp_path / "fresh"
    shutil.rmtree(other, ignore_errors=True)
    other.mkdir()
    if (directory / "sessions").exists():
        shutil.copytree(directory / "sessions", other / "sessions")
    return shown(command, other)


def put_back(directory):
    """Put the times of the sessions folder and every file in it before the index's time."""
    then = (directory / "index.db").stat().st_mtime_ns - 3600 * 10**9
    sessions = directory / "sessions"
    for path in (*sessions.iterdir(), sessions):
        os.utime(path, ns=(then, then), follow_symlinks=False)


def first(directory, *calls):
    """A closed session of the shop on day 1 with these calls."""
    made = started(directory, day(1))
    for name in calls:
        run(made, name, {"ticket_id": 1})
    made.close("close")
    return made


def second(directory):
    made = started(directory, day(2))
    run(made, "get_tickets", {"status": "open"})
    made.close("close")
    return made


def triage(directory, number=3):
    made = started(directory, day(number))
    for name in ("get_tickets", "get_ticket_by_id", "get_customer_by_id", "get_customer_by_id"):
        run(made, name, {"ticket_id": 1})
    made.close("close")
    return made


@pytest.fixture
def rebuilds(monkeypatch):
    """The directories the index is rebuilt for, in order."""
    seen = []

    def counted(directory):
        seen.append(directory)
        return reindex(directory)

    monkeypatch.setattr(report_module, "reindex", counted)
    return seen


@pytest.fixture
def shop(tmp_path):
    directory = tmp_path / "rec"
    first(directory, "get_tickets", "get_ticket_by_id")
    second(directory)
    return directory


# 1 to 4: the folder changed and its times were put back


@each_command
def test_a_session_added_with_old_times_is_read(tmp_path, shop, command):
    before = shown(command, shop)
    triage(shop)
    put_back(shop)
    after = shown(command, shop)
    assert after == fresh(command, shop, tmp_path)
    assert after != before


@each_command
def test_a_session_replaced_by_another_of_another_size_is_read(tmp_path, shop, command):
    old = second(shop)
    before = shown(command, shop)
    old.recorder.path.unlink()
    triage(shop, 2)
    put_back(shop)
    assert len(list((shop / "sessions").iterdir())) == 3
    after = shown(command, shop)
    assert after == fresh(command, shop, tmp_path)
    assert after != before


@each_command
@pytest.mark.parametrize("which", ["one", "all"])
def test_a_session_removed_is_left_out(tmp_path, command, which):
    directory = tmp_path / "rec"
    kept = second(directory)
    gone = triage(directory)
    before = shown(command, directory)
    gone.recorder.path.unlink()
    if which == "all":
        kept.recorder.path.unlink()
    put_back(directory)
    after = shown(command, directory)
    assert after == fresh(command, directory, tmp_path)
    assert after != before


@each_command
def test_a_session_file_that_grew_is_read_whole(tmp_path, command):
    directory = tmp_path / "rec"
    second(directory)
    growing = started(directory, day(3))
    run(growing, "get_tickets", {"status": "open"})
    before = shown(command, directory)
    for name in ("get_ticket_by_id", "get_customer_by_id", "get_customer_by_id"):
        run(growing, name, {"ticket_id": 1})
    put_back(directory)
    after = shown(command, directory)
    assert after == fresh(command, directory, tmp_path)
    assert after != before


# 5: an unchanged folder


@each_command
@pytest.mark.parametrize("extra", [False, True], ids=["sessions", "with other files"])
def test_an_unchanged_folder_is_not_rebuilt(shop, command, rebuilds, extra):
    if extra:
        (shop / "sessions" / "notes.txt").write_text("Call the shop.")
        (shop / "sessions" / "torn.jsonl").write_text("not a session\n")
        (shop / "sessions" / "empty.jsonl").write_text("")
    once = shown(command, shop)
    assert rebuilds == [shop]
    put_back(shop)
    assert shown(command, shop) == once
    assert shown(command, shop) == once
    assert rebuilds == [shop]


# 6: a row that cannot be read, and no table


def saved_as(column_values):
    return [
        "CREATE TABLE saved AS SELECT * FROM built_from",
        "DROP TABLE built_from",
        "CREATE TABLE built_from (files, digest)",
        f"INSERT INTO built_from SELECT {column_values} FROM saved",
        "DROP TABLE saved",
    ]


DAMAGES = {
    "no row": ["DELETE FROM built_from"],
    "two rows": ["INSERT INTO built_from SELECT * FROM built_from"],
    "two rows that differ": ["INSERT INTO built_from SELECT files + 1, digest FROM built_from"],
    "files NULL": saved_as("NULL, digest"),
    "digest NULL": saved_as("files, NULL"),
    "files text": ["UPDATE built_from SET files = 'many'"],
    "files real": ["UPDATE built_from SET files = files + 0.5"],
    "files negative": ["UPDATE built_from SET files = -1"],
    "digest number": saved_as("files, 7"),
    "digest blob": ["UPDATE built_from SET digest = CAST(digest AS BLOB)"],
    "digest short": ["UPDATE built_from SET digest = substr(digest, 2)"],
    "digest long": ["UPDATE built_from SET digest = digest || 'a'"],
    "digest very long": ["UPDATE built_from SET digest = replace(hex(zeroblob(500000)), '0', 'a')"],
    "digest not hex": ["UPDATE built_from SET digest = upper(digest)"],
}


def damage(directory, statements):
    import sqlite3

    connection = sqlite3.connect(directory / "index.db")
    try:
        for statement in statements:
            connection.execute(statement)
        connection.commit()
    finally:
        connection.close()


@each_command
@pytest.mark.parametrize("name", DAMAGES)
def test_a_row_that_cannot_be_read_beside_session_files_is_rebuilt(
    tmp_path, shop, command, rebuilds, name
):
    expected = shown(command, shop)
    assert fresh(command, shop, tmp_path) == expected
    damage(shop, DAMAGES[name])
    rebuilds.clear()
    assert shown(command, shop) == expected
    assert rebuilds == [shop]


@each_command
def test_a_row_that_cannot_be_read_beside_one_session_file_is_rebuilt(tmp_path, command, rebuilds):
    directory = tmp_path / "rec"
    triage(directory)
    expected = shown(command, directory)
    damage(directory, DAMAGES["no row"])
    rebuilds.clear()
    assert shown(command, directory) == expected
    assert rebuilds == [directory]


@each_command
@pytest.mark.parametrize("name", DAMAGES)
def test_a_row_that_cannot_be_read_without_a_sessions_folder_leaves_the_index_as_it_is(
    shop, command, rebuilds, name
):
    shown(command, shop)
    shutil.rmtree(shop / "sessions")
    expected = shown(command, shop)
    damage(shop, DAMAGES[name])
    rebuilds.clear()
    assert shown(command, shop) == expected
    assert rebuilds == []


@each_command
@pytest.mark.parametrize("name", DAMAGES)
def test_a_row_that_cannot_be_read_beside_an_empty_sessions_folder_leaves_the_index_as_it_is(
    shop, command, rebuilds, name
):
    shown(command, shop)
    damage(shop, DAMAGES[name])
    shutil.rmtree(shop / "sessions")
    expected = shown(command, shop)
    (shop / "sessions").mkdir()
    put_back(shop)
    rebuilds.clear()
    assert shown(command, shop) == expected
    assert rebuilds == []


@each_command
def test_an_index_without_the_table_is_rebuilt_beside_session_files(tmp_path, shop, command):
    expected = shown(command, shop)
    damage(shop, ["DROP TABLE built_from"])
    assert shown(command, shop) == expected == fresh(command, shop, tmp_path)


@each_command
def test_an_index_without_the_table_and_no_session_file_is_refused(shop, command):
    shown(command, shop)
    shutil.rmtree(shop / "sessions")
    damage(shop, ["DROP TABLE built_from"])
    assert shown(command, shop) == (2, "", f"vetlayer: {UNUSABLE}\n")


@each_command
def test_an_index_of_version_three_is_rebuilt_beside_session_files(tmp_path, shop, command):
    expected = shown(command, shop)
    damage(shop, ["PRAGMA user_version = 3"])
    assert shown(command, shop) == expected == fresh(command, shop, tmp_path)


@each_command
def test_an_index_of_version_three_and_no_session_file_is_refused(shop, command):
    shown(command, shop)
    shutil.rmtree(shop / "sessions")
    damage(shop, ["PRAGMA user_version = 3"])
    assert shown(command, shop) == (2, "", f"vetlayer: {UNUSABLE}\n")


def test_the_help_of_report_says_when_the_index_is_rebuilt():
    out = invoke("report", "--help").stdout.replace("\u2502", " ")
    assert (
        "Rebuilds <PATH>/index.db first when it is missing, older than the session files, or "
        "built from session files of other names, sizes or permissions."
    ) in " ".join(out.split())


def test_the_paragraph_of_the_help_of_report_has_no_short_line():
    from vetlayer.cli import report as command

    lines = [line for line in command.__doc__.split("\n\n")[1].splitlines() if line.strip()]
    assert all(len(line) >= 85 for line in lines[:-1]), lines


# Permissions


def made_unreadable(paths):
    """Take the read bit from each path; False, with the bits put back, when the process can
    read the first one anyway."""
    for path in paths:
        path.chmod(0)
    if os.access(paths[0], os.R_OK):
        for path in paths:
            path.chmod(0o600)
        return False
    return True


@pytest.mark.parametrize("command", [lint, playbook], ids=["lint", "playbook"])
def test_session_files_made_readable_after_a_refusal_are_read(tmp_path, command):
    directory = tmp_path / "rec"
    second(directory)
    triage(directory)
    paths = sorted((directory / "sessions").iterdir())
    if not made_unreadable(paths):
        pytest.skip("files are readable whatever their mode here")
    try:
        refused = shown(command, directory)
    finally:
        for path in paths:
            path.chmod(0o600)
    assert refused == (2, "", f"{files_left_out_line(2, 2)}\nvetlayer: {NO_SESSION}\n")
    read = shown(command, directory)
    assert read[0] == 0 and read == fresh(command, directory, tmp_path)
    assert shown(command, directory) == read


def test_report_reads_a_session_file_made_readable(tmp_path):
    directory = tmp_path / "rec"
    second(directory)
    other = triage(directory)
    if not made_unreadable([other.recorder.path]):
        pytest.skip("files are readable whatever their mode here")
    try:
        one = report(directory)
    finally:
        other.recorder.path.chmod(0o600)
    assert one.exit_code == 0 and "Sessions: 1\n" in one.stdout
    two = report(directory)
    assert two.exit_code == 0 and "Sessions: 2\n" in two.stdout


@each_command
def test_a_sessions_folder_that_cannot_be_listed_leaves_a_matching_index_as_it_is(
    shop, command, rebuilds
):
    before = shown(command, shop)
    rebuilds.clear()
    folder = shop / "sessions"
    folder.chmod(0)
    try:
        if os.access(folder, os.R_OK):
            pytest.skip("folders can be listed whatever their mode here")
        result = shown(command, shop)
    finally:
        folder.chmod(0o700)
    assert rebuilds == []
    if command is lint:
        assert result == (2, "", f"vetlayer: {CANNOT_READ}\n")
    else:
        assert result == before and result[0] == 0
