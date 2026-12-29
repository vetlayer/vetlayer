"""The report of lines the guard refused because `jsonrpc` at their top was not exactly "2.0"."""

from vetlayer.report import GUARD_CAUSE_MEANINGS


def test_the_cause_has_its_meaning():
    assert GUARD_CAUSE_MEANINGS["jsonrpc_version"] == (
        'a message did not have "jsonrpc": "2.0" at its top'
    )
    causes = list(GUARD_CAUSE_MEANINGS)
    assert causes[causes.index("extra_key") + 1] == "jsonrpc_version"
