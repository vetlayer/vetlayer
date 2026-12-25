"""R8: errors are instructions.

Reads recorded sessions, not a tool list, and only as far as the recording allows. The recorder
writes the text of an error message only for the message of a protocol error (an `error` object
in the response; a result with `isError` true has no message to keep), only for a tool whose
`error.message` is on the keep list of `config.toml`, and only when the message has at most 256
characters. A longer message is not kept at all: it is not cut, it becomes a marker. Every other
message is a marker too.

With no kept message in the recording the rule has nothing to read: it finds nothing and is
reported as not checked, with `NO_ERRORS` when no recorded tool call returned an error and
`NOT_KEPT` when some did and none had a message kept. With some, it makes the smallest check the
kept text allows: per tool, how many kept messages have fewer than `MIN_WORDS` words. Words are
counted by white space, so a message in a language written without spaces between words counts as
short. A finding is info, its evidence is counts and the tool name, and no character of a message
leaves the counting.
"""

from vetlayer.rules.evidence import counted, recording_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Checked, Recorded

MIN_WORDS = 4
FIX = "make the error say what went wrong and what to do next"
ID = "R8"
TITLE = "Errors are instructions"
SEVERITY: Severity = "info"
NO_ERRORS = "R8 was not checked: no recorded tool call returned an error."
NOT_KEPT = (
    "R8 was not checked: no error message was kept in the recordings. A recording keeps only "
    "the message of a protocol error, of at most 256 characters, and only with error.message "
    "on the keep list of config.toml."
)


def check(recorded: Recorded) -> Checked:
    """Whether any kept message was read, and one finding per tool with kept messages of fewer
    than `MIN_WORDS` words, in tool name order."""
    seen = 0
    kept: dict[str, int] = {}
    short: dict[str, int] = {}
    for error in recorded.errors:
        seen += 1
        if error.words is None:
            continue
        kept[error.tool] = kept.get(error.tool, 0) + 1
        if error.words < MIN_WORDS:
            short[error.tool] = short.get(error.tool, 0) + 1
    findings = [
        Finding(
            rule=ID,
            severity=SEVERITY,
            tool=tool,
            message=(
                f"{short[tool]} of {counted(kept[tool], 'kept error message')} "
                f"{'has' if short[tool] == 1 else 'have'} fewer than {MIN_WORDS} words: {FIX}"
            ),
            fix=FIX,
            doc=doc_url(ID),
            evidence=[
                recording_evidence(
                    f"{short[tool]} of {counted(kept[tool], 'kept error message')}; "
                    f"fewer than {MIN_WORDS} words"
                )
            ],
        )
        for tool in sorted(short)
    ]
    if not kept:
        return Checked(False, [], NOT_KEPT if seen else NO_ERRORS)
    return Checked(True, findings)
