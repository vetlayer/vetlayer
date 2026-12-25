"""An index whose schema text is not UTF-8 is refused with the fixed sentence, and nothing of
the file is printed."""

import shutil
import sqlite3

import pytest
from index_sessions import initialize
from recording import Session, tool
from test_cli import invoke

from vetlayer.index import UNUSABLE, IndexUnavailable, open_index, reindex

MARK = b"LEAKMARK"


def damaged(directory):
    """A directory whose index holds a schema comment with an invalid byte after a marker."""
    made = Session(directory)
    initialize(made)
    made.list_tools([tool("get_ticket", ["ticket_id"])])
    made.close()
    reindex(directory)
    shutil.rmtree(directory / "sessions")  # with sessions beside it, a damaged index is rebuilt
    database = sqlite3.connect(directory / "index.db")
    database.execute("CREATE TABLE extra (a TEXT /* LEAKMARK zz */)")
    database.commit()
    database.close()
    path = directory / "index.db"
    data = path.read_bytes()
    assert b"LEAKMARK zz" in data
    path.write_bytes(data.replace(b"LEAKMARK zz", b"LEAKMARK\xffzz"))


def test_open_index_refuses_it_with_the_fixed_sentence(tmp_path):
    damaged(tmp_path)
    with pytest.raises(IndexUnavailable) as refused:
        open_index(tmp_path / "index.db")
    assert str(refused.value) == UNUSABLE


@pytest.mark.parametrize("args", [["report", "--dir"], ["lint", "--from-recording"]])
def test_the_commands_refuse_it_without_printing_the_file(tmp_path, args):
    damaged(tmp_path)
    result = invoke(*args, str(tmp_path))
    assert result.exit_code == 2
    assert result.stderr == f"vetlayer: {UNUSABLE}\n"
    assert MARK.decode() not in result.stdout + result.stderr
