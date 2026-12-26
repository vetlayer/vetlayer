"""R12: cap the tool calls a session may make.

Reads recorded sessions, not a tool list. A session is over the limit when it made more than
`DEFAULT_LIMIT` `tools/call` requests (the limit is provisional and can be given); a session at
the limit is not. A call that the proxy's guard held or refused is not counted: it was not
passed on. One finding for the whole recording says how many sessions are over, of how
many, and the most tool calls in one. The evidence is those three numbers and the limit, and
names no text of a recording. With no session in the recording the rule has nothing to count
and is not checked.
"""

from vetlayer.rules.evidence import counted, recording_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Checked, Recorded

DEFAULT_LIMIT = 100
FIX = "cap the tool calls a session may make"
ID = "R12"
TITLE = "Cap tool calls per session"
SEVERITY: Severity = "warning"


def check(recorded: Recorded, limit: int = DEFAULT_LIMIT) -> Checked:
    """The finding for the sessions with more than `limit` tool calls, if there are any."""
    total = over = most = 0
    for calls in recorded.sessions:
        total += 1
        most = max(most, calls)
        over += calls > limit
    if not total:
        return Checked(False, [])
    if not over:
        return Checked(True, [])
    return Checked(
        True,
        [
            Finding(
                rule=ID,
                severity=SEVERITY,
                message=(
                    f"{over} of {counted(total, 'recorded session')} made more than "
                    f"{counted(limit, 'tool call')} (the most in one session: {most}): {FIX}"
                ),
                fix=FIX,
                doc=doc_url(ID),
                evidence=[
                    recording_evidence(
                        f"{over} of {total} sessions; the most calls in one: {most}; "
                        f"the limit: {limit}"
                    )
                ],
            )
        ],
    )
