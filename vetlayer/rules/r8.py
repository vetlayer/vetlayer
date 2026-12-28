"""R8: errors are instructions.

Reads recorded sessions, not a tool list. The rule fires for an error of fewer than `MIN_WORDS`
words, or one that names no tool other than the called one and no parameter. A recording holds no
error text for this, but facts the recorder wrote about it (door 9 of `vetlayer.record`, which says
what counts as a word and as a name), of which the rule reads three: the number of its words,
whether it names a tool of the session other than the called one, and whether it names a parameter
of the called tool. The called tool's own name tells the agent nothing it did not know: the
official Python SDK starts every tool exception with it. No setting of `config.toml` is needed.
Words are counted by white space, so a message in a language written without spaces between words
counts as short. The answer to a call that the proxy's guard held or refused is the proxy's own and
is not read. A finding is info, one per tool, and its evidence is counts and the tool name.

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
When the index left out session files, as files that could not be read or that hold no recording
(`Recorded.files_left_out`), what they hold is not known: `FILES_LEFT_OUT` in place of `NO_ERRORS`
and `NO_WORD_COUNT` when no number of words was read, `DID_NOT_SEE_FILES` last when some were.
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
    "the message has, or whether it names another tool or a parameter."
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
FILES_LEFT_OUT = (
    "R8 was not checked: the index left out session files that could not be read or hold no "
    "recording, and the files it read give no error message with a number of words."
)
DID_NOT_SEE_FILES = (
    "R8 did not see every session file: the index left out session files that could not be "
    "read or hold no recording."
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


def _said(count: int, total: int, verb: tuple[str, str], what: str, noun: bool = True) -> str:
    """The clause for `count` of `total` error messages, its verb singular when either number is
    one. Without `noun` it leaves out the words "error messages", as a second clause does."""
    messages = counted(total, "error message") if noun else f"{total}"
    return f"{count} of {messages} {verb[count == 1 or total == 1]} {what}"


def _finding(tool: str, counts: _Counts) -> Finding:
    def short(noun: bool = True) -> str:
        what = f"fewer than {MIN_WORDS} words"
        return _said(counts.short, counts.total, ("have", "has"), what, noun)

    def nameless(noun: bool = True) -> str:
        return _said(
            counts.nameless, counts.total, ("name", "names"), "no other tool and no parameter", noun
        )

    if not counts.short:
        message = nameless()
    elif not counts.nameless:
        message = short()
    else:
        message = f"{short()}, {nameless(False)}"
    unknown = f" (not known for {counts.unknown} of {counts.total})" if counts.unknown else ""
    return Finding(
        rule=ID,
        severity=SEVERITY,
        tool=tool,
        message=f"{message}: {FIX}",
        fix=FIX,
        doc=doc_url(ID),
        evidence=[recording_evidence(f"{short()}, {nameless(False)}{unknown}")],
    )


def check(recorded: Recorded, indexed: int | None = None) -> Checked:
    """Whether any error with a number of words was read, and one finding per tool with messages
    of fewer than `MIN_WORDS` words or that name no other tool and no parameter, in tool name order.

    `indexed` is how many calls answered with an error the index counts. When the session files
    gave fewer than that, some could not be read: with no number of words the note is `NOT_READ`,
    in place of saying that there were no errors or no numbers; with some it is `DID_NOT_SEE`,
    after `NOT_IN_FULL` when that is said too. Session files the index left out make the note
    `FILES_LEFT_OUT` in place of saying that there were no errors or no numbers, and add
    `DID_NOT_SEE_FILES` after the others when the rule ran.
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
        if short_read:
            reason = NOT_READ
        elif recorded.files_left_out:
            reason = FILES_LEFT_OUT
        elif seen:
            reason = NO_WORD_COUNT
        else:
            reason = NO_ERRORS_PASSED_ON if recorded.left_out else NO_ERRORS
        return Checked(False, [], (reason,))
    findings = [
        _finding(tool, counts)
        for tool, counts in sorted(tools.items())
        if counts.short or counts.nameless
    ]
    notes = (
        (() if in_full else (NOT_IN_FULL,))
        + ((DID_NOT_SEE,) if short_read else ())
        + ((DID_NOT_SEE_FILES,) if recorded.files_left_out else ())
    )
    return Checked(True, findings, notes)
