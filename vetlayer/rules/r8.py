"""R8: errors are instructions.

Reads recorded sessions, not a tool list. The rule fires for an error of fewer than `MIN_WORDS`
words, or one that names no tool and no parameter. A recording holds no error text for this, but
three facts the recorder wrote about it (door 9 of `vetlayer.record`, which says what counts as a
word and as a name): the number of its words, whether it names a tool of the session, and
whether it names a parameter of the called tool. No setting of `config.toml` is needed. Words are
counted by white space, so a message in a language written without spaces between words counts as
short. The answer to a call that the proxy's guard held or refused is the proxy's own and is not
read. A finding is info, one per tool, and its evidence is counts and the tool name.

What a recording does not say is never counted against the server. A message is nameless only
when both facts are known and false. An error without a number of words, from a recorder that did
not write the facts or one that could not have them, is in no count; when such a recording kept
the message, its words are counted and what it names is not known. `NOT_IN_FULL` is said when the
rule ran and some error lacked a fact it needed.

With no number of words in the recording the rule has nothing to read: it finds nothing and is
reported as not checked, with `NO_ERRORS` when no recorded tool call returned an error
(`NO_ERRORS_PASSED_ON` when the guard held or refused calls) and `NO_WORD_COUNT` when some did.
When the index counts more calls that returned an error than the session files that could be read
hold, the rule says so: `NOT_READ` in place of the other two when no number of words was read
(the rule is not checked), `DID_NOT_SEE` when some were (the rule ran on part of the errors).
"""

from dataclasses import dataclass

from vetlayer.rules.evidence import counted, recording_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.recorded import Checked, Recorded

MIN_WORDS = 15
FIX = "make the error say what went wrong and what to do next"
ID = "R8"
TITLE = "Errors are instructions"
SEVERITY: Severity = "info"
NOT_IN_FULL = (
    "R8 could not check every error in full: for some, the recordings do not say how many words "
    "the message has, or whether it names a tool or a parameter."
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
NO_WORD_COUNT = (
    "R8 was not checked: the recordings do not say how many words any error message has."
)


@dataclass
class _Counts:
    """The messages of one tool that have a number of words, and those of them that are short,
    that name nothing, and of which it is not known whether they name something."""

    total: int = 0
    short: int = 0
    nameless: int = 0
    unknown: int = 0


def _said(count: int, of: str, one: str, many: str) -> str:
    """`count` of the messages, with the verb in the form for one or for many."""
    return f"{count} of {of} {one if count == 1 or of.startswith('1 ') else many}"


def _finding(tool: str, counts: _Counts) -> Finding:
    messages = counted(counts.total, "error message")

    def short(of: str) -> str:
        return _said(counts.short, of, "has", "have") + f" fewer than {MIN_WORDS} words"

    def nameless(of: str) -> str:
        return _said(counts.nameless, of, "names", "name") + " no tool and no parameter"

    total = f"{counts.total}"
    if not counts.short:
        message = nameless(messages)
    elif not counts.nameless:
        message = short(messages)
    else:
        message = f"{short(messages)}, {nameless(total)}"
    unknown = f" (not known for {counts.unknown} of {total})" if counts.unknown else ""
    return Finding(
        rule=ID,
        severity=SEVERITY,
        tool=tool,
        message=f"{message}: {FIX}",
        fix=FIX,
        doc=doc_url(ID),
        evidence=[recording_evidence(f"{short(messages)}, {nameless(total)}{unknown}")],
    )


def check(recorded: Recorded, indexed: int | None = None) -> Checked:
    """Whether any error with a number of words was read, and one finding per tool with messages
    of fewer than `MIN_WORDS` words or that name no tool and no parameter, in tool name order.

    `indexed` is how many calls answered with an error the index counts. When the session files
    gave fewer than that, some could not be read: with no number of words the note is `NOT_READ`,
    in place of saying that there were no errors or no numbers; with some it is `DID_NOT_SEE`,
    after `NOT_IN_FULL` when that is said too.
    """
    seen = 0
    in_full = True
    tools: dict[str, _Counts] = {}
    for error in recorded.errors:
        seen += 1
        if error.words is None:
            in_full = False
            continue
        counts = tools.setdefault(error.tool, _Counts())
        counts.total += 1
        counts.short += error.words < MIN_WORDS
        names = (error.names_tool, error.names_param)
        if True not in names:
            if None in names:
                counts.unknown += 1
                in_full = False
            else:
                counts.nameless += 1
    short_read = indexed is not None and seen < indexed
    if not tools:
        none = NO_ERRORS_PASSED_ON if recorded.left_out else NO_ERRORS
        reason = NOT_READ if short_read else NO_WORD_COUNT if seen else none
        return Checked(False, [], (reason,))
    findings = [
        _finding(tool, counts)
        for tool, counts in sorted(tools.items())
        if counts.short or counts.nameless
    ]
    notes = (() if in_full else (NOT_IN_FULL,)) + ((DID_NOT_SEE,) if short_read else ())
    return Checked(True, findings, notes)
