"""What the rules that read recordings are given: counts and tool names, never recorded text.

`Recorded` holds three streams, each read once by the rule that needs it: the number of tool
calls of each session, the size of the answer to each tool call, and for each call answered with
an error the number of words of its kept message. A call that the proxy's guard held or refused
never reached the server and is in none of the three; `left_out` is how many such calls there are,
and with one or more the rules say that they are about the calls that were passed on. A tool name
is one the index validated.
"""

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
    """One call answered with an error: the tool, and the words of the message the recorder
    kept (None when it kept none)."""

    tool: str
    words: int | None


@dataclass(frozen=True)
class Recorded:
    """The counts the recording rules read. Each stream may be a one-shot iterator."""

    sessions: Iterable[int]
    answers: Iterable[Answer]
    errors: Iterable[ErrorFact]
    left_out: int = 0  # calls the guard held or refused, which are in none of the streams


class Checked(NamedTuple):
    """The outcome of a rule that reads recordings: whether it had anything to check, what it
    found, and the fixed sentences about what it did not check or did not read, in the order
    they are shown."""

    checked: bool
    findings: list[Finding]
    notes: tuple[str, ...] = ()
