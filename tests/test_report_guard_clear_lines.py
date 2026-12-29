"""The report of a guarded bike shop session with a refusal for each of the causes of the
clear-message rule: `unsafe_key` on a call, `not_a_message` on a line that is no call, and
`extra_key` on a request that is no call.

The session is recorded through the real proxy into a temporary directory, indexed with
`vetlayer reindex` and reported with `vetlayer report`. `guard_clear_lines_section.txt` is the
section "9. The guard" of that report; write it again by running the same steps, never by hand.
"""

import json
from pathlib import Path

from guard_proxy_support import Session, call, config, line
from test_cli import invoke

EXPECTED = Path(__file__).resolve().parent / "fixtures" / "report" / "guard_clear_lines_section.txt"
NOT_A_MESSAGE = b'{"jsonrpc":"2.0","id":15,"foo":1}\n'


def recorded_session(tmp_path: Path) -> Path:
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.held(line(call("delete_ticket", {"ticket_id": 7}, 2)), 2)
        session.dropped(NOT_A_MESSAGE)
        unsafe = line(call("get_tickets", {"<<": {"status": "open"}}, 3))
        session.refused(unsafe, 3, "unsafe_key")
        session.refused(line({"jsonrpc": "2.0", "id": 5, "method": "ping", "x": 1}), 5, "extra_key")
        session.works(4)
        session.finish()
    result = invoke("reindex", "--dir", str(session.directory))
    assert result.exit_code == 0, result.stderr
    return session.directory


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    assert result.exit_code == 0 and result.stderr == ""
    assert guard_section(result.stdout) == EXPECTED.read_text()


def test_the_json_report_counts_each_cause_once(tmp_path):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory), "--json")
    assert result.exit_code == 0 and result.stderr == ""
    found = json.loads(result.stdout)["guard"]
    assert found["refused_by_cause"] == [{"cause": "unsafe_key", "calls": 1}]
    assert found["refused_outside_calls"] == [
        {"cause": "extra_key", "count": 1},
        {"cause": "not_a_message", "count": 1},
    ]


def test_the_meaning_of_extra_key_names_the_keys_of_each_kind():
    from vetlayer.report import GUARD_CAUSE_MEANINGS

    assert GUARD_CAUSE_MEANINGS["extra_key"] == (
        "a message had a key at its top that does not belong to its kind: a request or a "
        "notification has only jsonrpc, id, method and params, an answer only jsonrpc, id, "
        "result and error"
    )
