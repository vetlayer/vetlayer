"""R8: errors are instructions.

Reads recorded sessions, not a tool list, and only as far as the recording allows. The recorder
writes the text of an error message only for the message of a protocol error (an `error` object
in the response; a result with `isError` true has no message to keep), only for a tool whose
`error.message` is on the keep list of `config.toml`, and only when the message has at most 256
characters. A longer message is not kept at all: it is not cut, it becomes a marker. Every other
message is a marker too.

The published rule fires for an error of fewer than 15 words, or one that names no tool and no
parameter. This checks the first part only, on the messages that were kept: per tool, how many
have fewer than `MIN_WORDS` words. Whether a message names a tool or a parameter is not checked,
and `LENGTH_ONLY` says so whenever a kept message was read, with findings or without.
Words are counted by white space, so a message in a language written without spaces between words
counts as short. The answer to a call that the proxy's guard held or refused is the proxy's own
and is not read. A finding is info, its evidence is counts and the tool name, and no character
of a message leaves the counting.

With no kept message in the recording the rule has nothing to read: it finds nothing and is
reported as not checked, with `NO_ERRORS` when no recorded tool call returned an error
(`NO_ERRORS_PASSED_ON` when the guard held or refused calls) and `NOT_KEPT` when some did and none
had a message kept. When the index counts more calls that returned an error than the session files
that could be read hold, the rule says so: `NOT_READ` in place of the other two when no kept
message was read (the rule is not checked), `DID_NOT_SEE` beside `LENGTH_ONLY` when some were (the
rule ran on part of the errors).
"""

from vetlayer.rules.evidence import counted, recording_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Checked, Recorded

MIN_WORDS = 15
FIX = "make the error say what went wrong and what to do next"
ID = "R8"
TITLE = "Errors are instructions"
SEVERITY: Severity = "info"
LENGTH_ONLY = (
    "R8 checked only the length of the kept error messages, not whether they name a tool or a "
    "parameter."
)
NO_ERRORS = "R8 was not checked: no recorded tool call returned an error."
NO_ERRORS_PASSED_ON = (
    "R8 was not checked: no tool call that was passed on to the server returned an error."
)
NOT_READ = (
    "R8 was not checked: the index counts more calls that returned an error than the session "
    "files that could be read hold."
)
DID_NOT_SEE = (
    "R8 did not see every error: the index counts more calls that returned an error than the "
    "session files that could be read hold."
)
NOT_KEPT = (
    "R8 was not checked: no error message was kept in the recordings. A recording keeps only "
    "the message of a protocol error, of at most 256 characters, and only with error.message "
    "on the keep list of config.toml."
)


def check(recorded: Recorded, indexed: int | None = None) -> Checked:
    """Whether any kept message was read, and one finding per tool with kept messages of fewer
    than `MIN_WORDS` words, in tool name order.

    `indexed` is how many calls answered with an error the index counts. When the session files
    gave fewer than that, some could not be read: with no kept message the note is `NOT_READ`,
    in place of saying that there were none or that none was kept; with some it is `DID_NOT_SEE`,
    after `LENGTH_ONLY`, which stands whenever a kept message was read.
    """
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
    short_read = indexed is not None and seen < indexed
    if not kept:
        none = NO_ERRORS_PASSED_ON if recorded.left_out else NO_ERRORS
        reason = NOT_READ if short_read else NOT_KEPT if seen else none
        return Checked(False, [], (reason,))
    notes = (LENGTH_ONLY, DID_NOT_SEE) if short_read else (LENGTH_ONLY,)
    return Checked(True, findings, notes)
