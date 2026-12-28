"""What the rules that read recordings are given: counts, tool names and yes-or-no facts, never
recorded text.

`Recorded` holds three streams, each read once by the rule that needs it: the number of tool calls
of each session, the size of the answer to each tool call, and for each call answered with an error
the number of words of its text and whether the text names another tool or a parameter. A call that
the proxy's guard held or refused never reached the server and is in none of the three; `left_out`
is how many such calls there are, and with one or more the rules say that they are about the calls
that were passed on. `files_left_out` is how many session files the index left out, as files that
could not be read or that hold no recording: what they hold is in none of the three. A tool name is
one the index validated."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from vetlayer.rules.finding import Finding


class Answer(NamedTuple):
    """One `tools/call`: the tool, and the recorded `bytes` of its answer (None when it has no
    paired answer or the answer has no size)."""

    tool: str
    size: int | None


class ErrorFact(NamedTuple):
    """One call answered with an error: the tool, the number of words of the error's text,
    whether the text names a tool other than the called one, and whether it names a parameter of
    the called one. None is for what the recording does not say."""

    tool: str
    words: int | None
    names_tool: bool | None = None
    names_param: bool | None = None


@dataclass(frozen=True)
class Recorded:
    """The counts the recording rules read. Each stream may be a one-shot iterator."""

    sessions: Iterable[int]
    answers: Iterable[Answer]
    errors: Iterable[ErrorFact]
    left_out: int = 0  # calls the guard held or refused, which are in none of the streams
    files_left_out: int = 0  # session files the index left out: not readable or no recording


class Checked(NamedTuple):
    """The outcome of a rule that reads recordings: whether it had anything to check, what it
    found, and the fixed sentences about what it did not check or did not read, in the order
    they are shown."""

    checked: bool
    findings: list[Finding]
    notes: tuple[str, ...] = ()
