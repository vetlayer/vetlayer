"""R8: errors are instructions.

Reads recorded sessions, not a tool list, and only as far as the recording allows. The recorder
keeps the text of an error message only for a tool whose `error.message` is on the keep list of
`config.toml`, and then at most 256 characters; every other message is a marker. With no kept
message in the recording the rule has nothing to read: it finds nothing and is reported as not
checked (`NOT_CHECKED`). With some, it makes the smallest check the kept text allows: per tool,
how many kept messages have fewer than `MIN_WORDS` words. That is an info finding with counts
and the tool name as evidence; no character of a message is read out of the counting.
"""

from vetlayer.rules.evidence import counted, surface_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Checked, Recorded

MIN_WORDS = 4
FIX = "make the error say what went wrong and what to do next"
ID = "R8"
TITLE = "Errors are instructions"
SEVERITY: Severity = "info"
NOT_CHECKED = (
    "R8 was not checked: no error message was kept in the recordings; "
    "it needs error.message on the keep list of config.toml."
)


def check(recorded: Recorded) -> Checked:
    """Whether any kept message was read, and one finding per tool with kept messages of fewer
    than `MIN_WORDS` words, in tool name order."""
    kept: dict[str, int] = {}
    short: dict[str, int] = {}
    for error in recorded.errors:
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
                surface_evidence(
                    f"{short[tool]} of {counted(kept[tool], 'kept error message')}; "
                    f"fewer than {MIN_WORDS} words"
                )
            ],
        )
        for tool in sorted(short)
    ]
    return Checked(bool(kept), findings)
