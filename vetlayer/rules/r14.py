"""R14: bound every result.

Reads recorded sessions, not a tool list. The size of an answer to `tools/call` is the `bytes`
the recorder wrote for it. An answer is over the limit when it is larger than `DEFAULT_LIMIT`
bytes (provisional; the limit can be given); one of exactly that size is not. A call with no
paired answer, or whose answer has no size, is not counted either way, and neither is one that
the proxy's guard held or refused, whose answer is the proxy's own. One finding per tool
that has an answer over the limit says how many of its measured answers are over, how many it
has, and the largest size. The evidence is those numbers and the limit. With no measured answer
in the recording the rule has nothing to measure and is not checked (`NO_ANSWERS`,
or `NO_ANSWERS_PASSED_ON` when the guard held or refused calls).
"""

from vetlayer.rules.evidence import counted, recording_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Checked, Recorded

DEFAULT_LIMIT = 50_000
FIX = "bound the size of what the tool returns, by paging it or capping it"
ID = "R14"
TITLE = "Bound every result"
SEVERITY: Severity = "warning"
NO_ANSWERS = "R14 was not checked: no recorded tool call has an answer with a size."
NO_ANSWERS_PASSED_ON = (
    "R14 was not checked: no tool call that was passed on to the server has an answer with a size."
)


def check(recorded: Recorded, limit: int = DEFAULT_LIMIT) -> Checked:
    """One finding per tool with answers larger than `limit` bytes, in tool name order."""
    measured: dict[str, int] = {}
    over: dict[str, int] = {}
    largest: dict[str, int] = {}
    for answer in recorded.answers:
        if answer.size is None:
            continue
        measured[answer.tool] = measured.get(answer.tool, 0) + 1
        largest[answer.tool] = max(largest.get(answer.tool, 0), answer.size)
        if answer.size > limit:
            over[answer.tool] = over.get(answer.tool, 0) + 1
    if not measured:
        return Checked(False, [], (NO_ANSWERS_PASSED_ON if recorded.left_out else NO_ANSWERS,))
    findings = [
        Finding(
            rule=ID,
            severity=SEVERITY,
            tool=tool,
            message=(
                f"{over[tool]} of {counted(measured[tool], 'measured answer')} "
                f"{'is' if over[tool] == 1 else 'are'} larger than {counted(limit, 'byte')} "
                f"(the largest is {largest[tool]} bytes): {FIX}"
            ),
            fix=FIX,
            doc=doc_url(ID),
            evidence=[
                recording_evidence(
                    f"{over[tool]} of {counted(measured[tool], 'measured answer')}; "
                    f"the largest: {largest[tool]} bytes; the limit: {limit}"
                )
            ],
        )
        for tool in sorted(over)
    ]
    return Checked(True, findings)
