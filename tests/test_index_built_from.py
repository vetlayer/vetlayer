"""`built_from`: the count of session files and the digest of the names and sizes an index is
built from, and the one row of the table `built_from` that `reindex` writes."""

import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from index_sessions import dump
from report_sessions import shop_sessions

import vetlayer.index as index_module
from vetlayer.index import TABLE_NAMES, built_from, is_session_file, open_index, reindex


def files(directory, **contents):
    """Session files of the given names (without `.jsonl`) and contents."""
    sessions = directory / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    for name, text in contents.items():
        (sessions / f"{name}.jsonl").write_text(text)
    return directory


def row(directory):
    connection = open_index(directory / "index.db")
    try:
        return connection.execute("SELECT files, digest FROM built_from").fetchall()
    finally:
        connection.close()


def test_the_table_is_one_of_the_index():
    assert TABLE_NAMES[-1] == "built_from"


def test_the_digest_is_sha256_in_hex(tmp_path):
    count, digest = built_from(files(tmp_path, a="x"))
    assert count == 1
    assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")


def test_no_sessions_folder_is_no_file(tmp_path):
    assert built_from(tmp_path) == built_from(files(tmp_path / "other"))
    assert built_from(tmp_path)[0] == 0


def test_only_session_files_count_as_they_count_for_reindex(tmp_path):
    files(tmp_path, a="x")
    (tmp_path / "sessions" / "notes.txt").write_text("Call the shop.")
    (tmp_path / "sessions" / ".jsonl").write_text("")
    assert built_from(tmp_path) == built_from(files(tmp_path / "other", a="x"))


def test_a_size_and_a_name_change_the_digest_and_a_time_does_not(tmp_path):
    base = built_from(files(tmp_path / "a", s="one"))
    assert built_from(files(tmp_path / "b", s="two")) == base
    assert built_from(files(tmp_path / "c", s="three"))[1] != base[1]
    assert built_from(files(tmp_path / "d", t="one"))[1] != base[1]
    path = tmp_path / "a" / "sessions" / "s.jsonl"
    os.utime(path, ns=(1, 1))
    os.utime(path.parent, ns=(1, 1))
    assert built_from(tmp_path / "a") == base


def test_the_order_of_listing_does_not_matter(tmp_path, monkeypatch):
    directory = files(tmp_path, a="1", b="22", c="333", d="4444")
    forward = built_from(directory)
    real = os.scandir

    class Reversed:
        def __init__(self, path):
            self.inner = real(path)

        def __enter__(self):
            return reversed(list(self.inner.__enter__()))

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

    monkeypatch.setattr(index_module.os, "scandir", Reversed)
    assert built_from(directory) == forward


def test_the_encoding_cannot_confuse_two_sets_of_names_and_sizes():
    digest = index_module._digest

    def sized(*entries):
        return digest([(name, None if size is None else (size, 0o600)) for name, size in entries])

    # Written one after the other without a length, these two are the same bytes.
    assert sized(("a.jsonl", 1), ("1b.jsonl", 2)) != sized(("a.jsonl", 11), ("b.jsonl", 2))
    assert sized(("ab.jsonl", 1)) != sized(("a", 1), ("b.jsonl", 1))
    assert sized(("a.jsonl", None)) != sized(("a.jsonl", 0))
    assert sized() != sized(("a.jsonl", None))
    # Without the length of a name, a name that holds the bytes of a size and of permission bits
    # reads as two entries.
    size = int.from_bytes(b"\x01" * 8, "big")
    bits = int.from_bytes(b"\x01" * 4, "big")
    joined = "x" + "\x01" * 13 + "y"
    assert digest([("x", (size, bits)), ("y", None)]) != digest([(joined, None)])
    assert digest([("a.jsonl", (1, 0o600))]) != digest([("a.jsonl", (1, 0o644))])


@pytest.mark.parametrize(
    ("name", "one"),
    [
        ("s_1.jsonl", True),
        (".x.jsonl", True),
        ("x.jsonl", True),
        ("ajsonl", False),
        ("abjsonl", False),
        (".jsonl", False),
        ("x.jsonl.tmp", False),
        ("x.JSONL", False),
    ],
)
def test_what_a_session_file_is_by_its_name(name, one):
    assert is_session_file(name) is one


def test_the_permission_bits_change_the_digest_and_a_copy_keeps_them(tmp_path):
    directory = files(tmp_path / "a", s="one")
    path = directory / "sessions" / "s.jsonl"
    path.chmod(0o600)
    private = built_from(directory)
    path.chmod(0o644)
    assert built_from(directory)[1] != private[1]
    path.chmod(0o600)
    assert built_from(directory) == private
    shutil.copytree(directory, tmp_path / "copy")
    assert built_from(tmp_path / "copy") == private


def test_a_name_that_cannot_be_encoded_as_utf8_has_a_digest(tmp_path):
    name = "s_\udcff.jsonl"
    assert len(index_module._digest([(name, (3, 0o600))])) == 64
    assert index_module._digest([(name, (3, 0o600))]) != index_module._digest(
        [("s_\ufffd.jsonl", (3, 0o600))]
    )
    (tmp_path / "sessions").mkdir()
    try:
        path = os.fsencode(tmp_path / "sessions") + b"/" + os.fsencode(name)
        with open(path, "wb") as made:
            made.write(b"abc")
        os.chmod(path, 0o600)
    except OSError:
        pytest.skip("this file system takes no such name")
    assert built_from(tmp_path) == (1, index_module._digest([(name, (3, 0o600))]))


def test_a_symlink_is_not_followed(tmp_path):
    target = tmp_path / "elsewhere.txt"
    target.write_text("x" * 10)
    files(tmp_path / "rec")
    (tmp_path / "rec" / "sessions" / "a.jsonl").symlink_to(target)
    before = built_from(tmp_path / "rec")
    target.write_text("x" * 1000)
    assert built_from(tmp_path / "rec") == before
    (tmp_path / "rec" / "sessions" / "b.jsonl").symlink_to(tmp_path / "gone.txt")
    assert built_from(tmp_path / "rec")[0] == 2


def test_a_file_that_vanishes_after_the_listing_has_the_marker(tmp_path, monkeypatch):
    directory = files(tmp_path, a="x", b="yy")
    present = built_from(directory)
    real = os.lstat

    def vanished(path, *args, **kwargs):
        if os.fsdecode(path).endswith("b.jsonl"):
            raise FileNotFoundError(path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(index_module.os, "lstat", vanished)
    count, digest = built_from(directory)
    assert count == 2 and digest != present[1]
    mode = (directory / "sessions" / "a.jsonl").lstat().st_mode & 0o7777
    assert digest == index_module._digest([("a.jsonl", (1, mode)), ("b.jsonl", None)])


def test_files_past_the_cap_change_the_count_and_not_the_digest(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_FILES", 2)
    capped = built_from(files(tmp_path / "a", a="1", b="2", c="3"))
    assert capped == (3, built_from(files(tmp_path / "b", a="1", b="2"))[1])
    (tmp_path / "a" / "sessions" / "c.jsonl").write_text("a longer file")
    assert built_from(tmp_path / "a") == capped
    (tmp_path / "a" / "sessions" / "d.jsonl").write_text("4")
    assert built_from(tmp_path / "a") == (4, capped[1])


def test_a_folder_that_cannot_be_listed_raises_os_error(tmp_path):
    (tmp_path / "sessions").write_text("")
    with pytest.raises(OSError):
        built_from(tmp_path)


# The row


def test_reindex_writes_the_one_row_of_the_folder(tmp_path):
    shop_sessions(tmp_path)
    reindex(tmp_path)
    assert row(tmp_path) == [built_from(tmp_path)]


def test_an_empty_folder_and_no_folder_have_their_row(tmp_path):
    reindex(tmp_path)
    assert row(tmp_path) == [built_from(tmp_path)]
    (tmp_path / "sessions").mkdir()
    reindex(tmp_path)
    assert row(tmp_path) == [built_from(tmp_path)]


def test_the_row_is_of_the_files_as_they_were_listed_before_they_were_read(tmp_path, monkeypatch):
    shop_sessions(tmp_path)
    real = index_module._load
    grown = []

    def growing(directory, name):
        if not grown:
            path = directory / "sessions" / name
            path.write_bytes(path.read_bytes() + b"\n")
            grown.append(name)
        return real(directory, name)

    listed = built_from(tmp_path)
    monkeypatch.setattr(index_module, "_load", growing)
    reindex(tmp_path)
    assert grown and row(tmp_path) == [listed] != [built_from(tmp_path)]


def test_the_same_files_elsewhere_with_other_times_give_the_same_rows(tmp_path):
    first = tmp_path / "first"
    shop_sessions(first)
    second = tmp_path / "second"
    shutil.copytree(first / "sessions", second / "sessions")
    for path in (*(second / "sessions").iterdir(), second / "sessions"):
        os.utime(path, ns=(10**18, 10**18))
    reindex(first)
    reindex(second)
    assert dump(first / "index.db") == dump(second / "index.db")
    assert len(dump(first / "index.db")["built_from"]) == 1


def test_the_table_holds_a_count_and_a_text(tmp_path):
    reindex(tmp_path)
    connection = sqlite3.connect(tmp_path / "index.db")
    try:
        columns = connection.execute("PRAGMA table_info(built_from)").fetchall()
    finally:
        connection.close()
    assert [(c[1], c[2], c[3]) for c in columns] == [
        ("files", "INTEGER", 1),
        ("digest", "TEXT", 1),
    ]


def test_the_module_docstring_names_the_table():
    assert "`built_from`" in index_module.__doc__
    assert Path(index_module.__file__).read_text().count("built_from (files INTEGER") == 1
