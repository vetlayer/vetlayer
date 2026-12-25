"""R14: bound every result.

Reads recorded sessions, not a tool list. The size of an answer to `tools/call` is the `bytes`
the recorder wrote for it. An answer is over the limit when it is larger than `DEFAULT_LIMIT`
bytes (provisional; the limit can be given); one of exactly that size is not. A call with no
paired answer, or whose answer has no size, is not counted either way. One finding per tool
that has an answer over the limit says how many of its measured answers are over, how many it
has, and the largest size. The evidence is those numbers and the limit.
"""

from vetlayer.rules.evidence import counted, surface_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Recorded

DEFAULT_LIMIT = 50_000
FIX = "bound the size of what the tool returns, by paging it or capping it"
ID = "R14"
TITLE = "Bound every result"
SEVERITY: Severity = "warning"


def check(recorded: Recorded, limit: int = DEFAULT_LIMIT) -> list[Finding]:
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
    return [
        Finding(
            rule=ID,
            severity=SEVERITY,
            tool=tool,
            message=(
                f"{over[tool]} of {counted(measured[tool], 'measured answer')} "
                f"{'is' if over[tool] == 1 else 'are'} larger than {limit} bytes "
                f"(the largest is {largest[tool]} bytes): {FIX}"
            ),
            fix=FIX,
            doc=doc_url(ID),
            evidence=[
                surface_evidence(
                    f"{over[tool]} of {counted(measured[tool], 'measured answer')}; "
                    f"the largest: {largest[tool]} bytes; the limit: {limit}"
                )
            ],
        )
        for tool in sorted(over)
    ]
