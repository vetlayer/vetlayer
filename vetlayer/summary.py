"""The facts of a lint report, worked out once for every renderer.

`summarize(report, server=...)` counts and orders what a `Report` holds and says it in the
fixed wording below. It is pure: no HTML, no Markdown, no I/O. A renderer takes the result and
works nothing out again; it only escapes and lays out.

Two kinds of string come back. Our own wording (headings, sentences, leads, chips, the rule
catalog) holds no character that needs escaping in HTML or Markdown; a test checks the whole
table (`ALL_WORDING`). Text that came from the server (tool names, descriptions, messages,
fixes, parameter names) is cleaned here (one line, printable characters only, cut to a length)
but never escaped: a renderer escapes it, always, with its own helper. The fields that can
hold served text are `Text`, `Served`, `Row.seen`, `Row.fix`, `ToolFinding.seen`,
`ToolFinding.fix`, the `served` sentences (when `served` is true), and the shared fix. The
server's name inside a lead is given by the caller already formatted for its format.
"""

import re
from dataclasses import dataclass, fields, replace
from typing import TYPE_CHECKING, Any, Literal

from vetlayer.rules import NOT_RUN, RULES, SEVERITY_ORDER, Finding, r8
from vetlayer.rules.r5 import MIN_WORDS
from vetlayer.surface import one_line

if TYPE_CHECKING:
    from vetlayer.render import ParameterReport, Report, ToolReport

Result = Literal["critical", "warning", "info", "clean", "needs"]

DESCRIPTION_SHOWN = 160  # characters of a description a report shows
TOOL_LINE_SHOWN = 90  # characters of it on a tool's line in the By tool list
NAME_SHOWN = 200
MESSAGE_SHOWN = 400
MAX_STEPS = 3
COUNT_LIMIT = 2**63 - 1
ELLIPSIS = "\u2026"

# ---------------------------------------------------------------- the catalog

GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("The surface", ("R1", "R2", "R3", "R4")),
    ("Each tool", ("R5", "R6", "R7", "R8")),
    ("Writes and safety", ("R9", "R10", "R11", "R12")),
    ("Workflows and results", ("R13", "R14")),
)
TITLES: dict[str, str] = {rule.id: rule.title for rule in (*RULES, *NOT_RUN)}
REGISTERED = frozenset(rule.id for rule in RULES)
CATALOG_IDS = tuple(rule_id for _, ids in GROUPS for rule_id in ids)

RESULT_WORDS = {
    "critical": "Critical",
    "warning": "Warning",
    "info": "Info",
    "clean": "Clean",
    "needs": "Needs a session",
}
RESULT_WORD_R13 = "Needs your playbooks"

# ---------------------------------------------------------------- the wording


@dataclass(frozen=True)
class Wording:
    """One row of the wording table, as templates.

    Fields: `heading` and `sentence` of a step, `section` the sentence inside the rule's own
    part of the report, and the three leads (`lead`, `lead_one` when one tool is meant,
    `lead_only` when the server has one tool; R8, R12 and R14 count sessions or recorded tools,
    not the server's tools, and have no `lead_only`). The `_one` forms are the singular ones.
    """

    heading: str
    heading_one: str
    sentence: str
    sentence_one: str
    section: str
    section_one: str
    lead: str
    lead_one: str
    lead_only: str = ""  # a rule whose count is not of tools leaves it empty and never uses it


R5_NONE_SAYS_WHEN = "None of them says when to reach for the tool."
R5_IT_DOES_NOT = "It does not say when to reach for the tool."
_R5_STEP = "{k} descriptions are under {words} words."
_R5_STEP_ONE = "1 description is under {words} words."
R5_LEAD_EMPTY = "{K} of {s}’s {N} tools have an empty description."
R5_LEAD_EMPTY_ONE = "{K} of {s}’s {N} tools has an empty description."
R5_LEAD_EMPTY_ONLY = "{S}’s only tool has an empty description."
_R6_STEP = "{k} tools ask for more than six required parameters or take a free-form object."
_R6_STEP_ONE = "1 tool asks for more than six required parameters or takes a free-form object."
_R7_STEP = "{k} tools list the allowed values in a description, with no enum in the schema."
_R7_STEP_ONE = "1 tool lists the allowed values in a description, with no enum in the schema."
R6_HEADING_REQUIRED = "Cut the required parameters"
R6_HEADING_OBJECTS = "Give object parameters a shape"
R6_HEADING_BOTH = "Cut the required parameters and give objects a shape"
_R4_STEP = "{k} tools look like the same action as another tool."
_R8_STEP = (
    "{k} tools have error messages of fewer than {limit} words, or that name no other tool and no "
    "parameter."
)
_R8_STEP_ONE = (
    "1 tool has error messages of fewer than {limit} words, or that name no other tool and no "
    "parameter."
)
_R12_STEP = (
    "{k} recorded sessions made more than {limit} {calls}, of the {n} read. "
    "The most in one session is {r}."
)
_R12_STEP_ONE = (
    "{k} recorded session made more than {limit} {calls}, of the {n} read. "
    "The most in one session is {r}."
)
# R12 for a recording in which the guard held or refused calls.
_R12_STEP_PASSED_ON = (
    "{k} recorded sessions had more than {limit} {calls} passed on to the server, of the {n} read. "
    "The most in one session is {r}."
)
_R12_STEP_PASSED_ON_ONE = (
    "{k} recorded session had more than {limit} {calls} passed on to the server, of the {n} read. "
    "The most in one session is {r}."
)
_R14_STEP = "{k} tools return answers larger than {limit} {bytes}."
_R14_STEP_ONE = "{k} tool returns answers larger than {limit} {bytes}."

WORDING: dict[str, Wording] = {
    "R1": Wording(
        heading="Name tools for tasks, not endpoints",
        heading_one="Name tools for tasks, not endpoints",
        sentence="{k} of the {n} names are a verb and a noun in the shape of a REST endpoint.",
        sentence_one="{k} of the {n} names is a verb and a noun in the shape of a REST endpoint.",
        section="{k} of the {n} tool names are a verb and a noun in the shape of a REST endpoint.",
        section_one=(
            "{k} of the {n} tool names is a verb and a noun in the shape of a REST endpoint."
        ),
        lead="{K} of {s}’s {N} tools are named like REST endpoints.",
        lead_one="{K} of {s}’s {N} tools is named like a REST endpoint.",
        lead_only="{S}’s only tool is named like a REST endpoint.",
    ),
    "R2": Wording(
        heading="Fold the tools that look like reads into fewer, broader ones",
        heading_one="Fold the tools that look like reads into fewer, broader ones",
        sentence="{r} tools look like reads and {w} look like writes. Reads can be few and broad.",
        sentence_one=(
            "{r} tools look like reads and {w} looks like a write. Reads can be few and broad."
        ),
        section="{r} tools look like reads and {w} look like writes.",
        section_one="{r} tools look like reads and {w} looks like a write.",
        lead="{S} has {R} tools that look like reads and {W} that look like writes.",
        lead_one="{S} has {R} tools that look like reads and {W} that looks like a write.",
        lead_only="{S} has {R} tools that look like reads and {W} that look like writes.",
    ),
    "R3": Wording(
        heading="Cut the always-on surface",
        heading_one="Cut the always-on surface",
        sentence="{n} tools, over the budget of {limit}.",
        sentence_one="{n} tools, over the budget of {limit}.",
        section="{n} tools, over the budget of {limit}.",
        section_one="{n} tools, over the budget of {limit}.",
        lead="{S} lists {N} tools, over the budget of {limit}.",
        lead_one="{S} lists {N} tools, over the budget of {limit}.",
        lead_only="{S} lists {N} tools, over the budget of {limit}.",
    ),
    "R4": Wording(
        heading="Keep one tool per action",
        heading_one="Keep one tool per action",
        sentence=_R4_STEP,
        sentence_one=_R4_STEP,
        section=_R4_STEP,
        section_one=_R4_STEP,
        lead="{K} of {s}’s {N} tools look like the same action as another tool.",
        lead_one="{K} of {s}’s {N} tools looks like the same action as another tool.",
        lead_only="{S}’s only tool looks like the same action as another tool.",
    ),
    "R5": Wording(
        heading="Write fuller descriptions for {k} tools",
        heading_one="Write a fuller description for one tool",
        sentence=_R5_STEP,
        sentence_one=_R5_STEP_ONE,
        section=_R5_STEP,
        section_one=_R5_STEP_ONE,
        lead="{K} of {s}’s {N} tools have a description under {words} words.",
        lead_one="{K} of {s}’s {N} tools has a description under {words} words.",
        lead_only="{S}’s only tool has a description under {words} words.",
    ),
    "R6": Wording(
        heading=R6_HEADING_BOTH,
        heading_one=R6_HEADING_BOTH,
        sentence=_R6_STEP,
        sentence_one=_R6_STEP_ONE,
        section=_R6_STEP,
        section_one=_R6_STEP_ONE,
        lead=(
            "{K} of {s}’s {N} tools ask for more than six required parameters "
            "or take a free-form object."
        ),
        lead_one=(
            "{K} of {s}’s {N} tools asks for more than six required parameters "
            "or takes a free-form object."
        ),
        lead_only=(
            "{S}’s only tool asks for more than six required parameters "
            "or takes a free-form object."
        ),
    ),
    "R7": Wording(
        heading="List allowed values as enums",
        heading_one="List allowed values as enums",
        sentence=_R7_STEP,
        sentence_one=_R7_STEP_ONE,
        section=_R7_STEP,
        section_one=_R7_STEP_ONE,
        lead="{K} of {s}’s {N} tools take free text where the allowed values are known.",
        lead_one="{K} of {s}’s {N} tools takes free text where the allowed values are known.",
        lead_only="{S}’s only tool takes free text where the allowed values are known.",
    ),
    "R9": Wording(
        heading="Add a confirmation step to {k} tools that look like writes",
        heading_one="Add a confirmation step to one tool that looks like a write",
        sentence=(
            "None has a confirmation parameter, and no propose or confirm tool sits beside it."
        ),
        sentence_one=(
            "It has no confirmation parameter, and no propose or confirm tool sits beside it."
        ),
        section=(
            "Each of these looks like a write, and has no confirmation parameter and "
            "no propose or confirm tool beside it."
        ),
        section_one=(
            "It looks like a write, and has no confirmation parameter and "
            "no propose or confirm tool beside it."
        ),
        lead="{K} of {s}’s {N} tools look like writes with no confirmation step.",
        lead_one="{K} of {s}’s {N} tools looks like a write with no confirmation step.",
        lead_only="{S}’s only tool looks like a write with no confirmation step.",
    ),
    "R8": Wording(
        heading="Make the error messages say what to do next",
        heading_one="Make the error messages say what to do next",
        sentence=_R8_STEP,
        sentence_one=_R8_STEP_ONE,
        section=_R8_STEP,
        section_one=_R8_STEP_ONE,
        lead=_R8_STEP,
        lead_one=_R8_STEP_ONE,
    ),
    "R11": Wording(
        heading="Make {k} tools that look like writes safe to retry",
        heading_one="Make one tool that looks like a write safe to retry",
        sentence="None takes an idempotency key, so a retried call may repeat the write.",
        sentence_one="It takes no idempotency key, so a retried call may repeat the write.",
        section=(
            "Each of these looks like a write and takes no idempotency key, "
            "so a retried call may repeat the write."
        ),
        section_one=(
            "It looks like a write and takes no idempotency key, "
            "so a retried call may repeat the write."
        ),
        lead="{K} of {s}’s {N} tools may repeat a write when a call is retried.",
        lead_one="{K} of {s}’s {N} tools may repeat a write when a call is retried.",
        lead_only="{S}’s only tool may repeat a write when a call is retried.",
    ),
    "R12": Wording(
        heading="Cap the tool calls a session may make",
        heading_one="Cap the tool calls a session may make",
        sentence=_R12_STEP,
        sentence_one=_R12_STEP_ONE,
        section=_R12_STEP,
        section_one=_R12_STEP_ONE,
        lead="{k} recorded sessions made more than {limit} {calls}.",
        lead_one="{k} recorded session made more than {limit} {calls}.",
    ),
    "R14": Wording(
        heading="Bound what the tools return",
        heading_one="Bound what a tool returns",
        sentence=_R14_STEP,
        sentence_one=_R14_STEP_ONE,
        section=_R14_STEP,
        section_one=_R14_STEP_ONE,
        lead=_R14_STEP,
        lead_one=_R14_STEP_ONE,
    ),
}

R12_PASSED_ON = replace(
    WORDING["R12"],
    sentence=_R12_STEP_PASSED_ON,
    sentence_one=_R12_STEP_PASSED_ON_ONE,
    section=_R12_STEP_PASSED_ON,
    section_one=_R12_STEP_PASSED_ON_ONE,
    lead="{k} recorded sessions had more than {limit} {calls} passed on to the server.",
    lead_one="{k} recorded session had more than {limit} {calls} passed on to the server.",
)

# The pieces of the sentence inside R5's part of the report.
R5_UNDER = "{k} descriptions are under {words} words"
R5_UNDER_ONE = "{k} description is under {words} words"
R5_SOME_EMPTY = ", {e} of them empty"
R5_ALL_EMPTY = "{k} descriptions are empty"
R5_ALL_EMPTY_ONE = "{k} description is empty"
R5_MORE = "{i} more are long enough but say nothing about when to use the tool"
R5_MORE_ONE = "{i} more is long enough but says nothing about when to use the tool"
R5_ONLY_INFO = "{i} descriptions are long enough but say nothing about when to use the tool"
R5_ONLY_INFO_ONE = "{i} description is long enough but says nothing about when to use the tool"
R4_ONE_PAIR = "Two tools look like the same action."

NO_FINDINGS = "No findings"
NO_DESCRIPTION = "No description"
FIX_LABEL = "Fix"
R1_MATCHING = "Named like an endpoint"
R1_OTHERS = "Not named like an endpoint"
WHOLE_SURFACE = "The whole surface"
WHOLE_SURFACE_CHIP = "whole surface"
RECORDINGS = "The recordings"
RECORDINGS_CHIP = "recordings"
ONE_PAIR = "1 pair"
SOME_CRITICAL = ", {c} of them critical"
FALLBACK_LEAD = "Start with {id}: {title}."
UNKNOWN_LEAD = "Start with {id}."
NOTHING_TO_FIX = "Nothing to fix. Every rule that reads a tool list came back clean."
NOTHING_FIRST = "Nothing to fix first. What was found is for information only."
NO_TOOLS = "The server listed no tools, so there was nothing to check."
NO_TOOLS_RECORDED = (
    "The server listed no tools, so the rules that read a tool list had nothing to check."
)
NO_TOOL_LIST = "No tool list was read, so the rules that need one did not run."
READ_NO_LIST = "No tool list was read."
RESULT_WORD_TOOL_LIST = "Needs a tool list"
RESULT_WORD_NOT_CHECKED = "Not checked"
CI_SENTENCE = "Run the same check in CI so it stays that way."
CI_COMMAND = "vetlayer lint --url https://mcp.example.com/mcp --fail-on warning"

SENTENCE_FOUND = "{a} found something"
SENTENCE_CLEAN = "{b} are clean"
SENTENCE_CLEAN_ONE = "{b} is clean"
# For R8 when it found nothing and could not check every error, or not every error in full.
RESULT_WORD_AS_CHECKED = "Clean as far as checked"
SENTENCE_AS_CHECKED = "1 is clean as far as checked"
SENTENCE_NEEDS = "{c} need a recorded session"
SENTENCE_NEEDS_ONE = "{c} needs a recorded session"
SENTENCE_OTHER = "{c} need more than a tool list or recordings"
SENTENCE_OTHER_ONE = "{c} needs more than a tool list or recordings"
RESULT_WORD_AUTH = "Needs the auth configuration"
SENTENCE_LIST = "{c} need a tool list"
SENTENCE_LIST_ONE = "{c} needs a tool list"
SENTENCE_UNCHECKED = "{c} were not checked"
SENTENCE_UNCHECKED_ONE = "{c} was not checked"
CLEAN_LINE = "{ids} ran and found nothing."
THIS_SERVER = "this server"
THIS_SERVER_START = "This server"
READ_NONE = "No tools."
READ_ONE = "The tool name, as the server lists it."
READ_SAME = "The {n} tool names look the same here."
READ_DIFFERENT = "The {k} tool names that look different here, in the order the server lists them."
READ_NAMES = "The {k} tool names, in the order the server lists them."
NOT_FOUND_TOOLS = "{c} tools have no findings."
NOT_FOUND_TOOLS_ONE = "{c} tool has no findings."


def _collect_wording() -> tuple[str, ...]:
    """Every string of our own wording, for the test that none needs escaping."""
    found: list[str] = []
    for row in (*WORDING.values(), R12_PASSED_ON):
        found.extend(getattr(row, f.name) for f in fields(row))
    found.extend(
        [
            R5_NONE_SAYS_WHEN,
            R5_IT_DOES_NOT,
            R5_UNDER,
            R5_UNDER_ONE,
            R5_SOME_EMPTY,
            R5_ALL_EMPTY,
            R5_ALL_EMPTY_ONE,
            R5_LEAD_EMPTY,
            R5_LEAD_EMPTY_ONE,
            R5_LEAD_EMPTY_ONLY,
            R5_MORE,
            R5_MORE_ONE,
            R5_ONLY_INFO,
            R5_ONLY_INFO_ONE,
            R4_ONE_PAIR,
            _R8_STEP,
            _R8_STEP_ONE,
            _R12_STEP,
            _R12_STEP_ONE,
            _R14_STEP,
            _R14_STEP_ONE,
            R6_HEADING_REQUIRED,
            R6_HEADING_OBJECTS,
            R6_HEADING_BOTH,
            NO_FINDINGS,
            NO_DESCRIPTION,
            FIX_LABEL,
            R1_MATCHING,
            R1_OTHERS,
            WHOLE_SURFACE,
            WHOLE_SURFACE_CHIP,
            RECORDINGS,
            RECORDINGS_CHIP,
            NO_TOOLS_RECORDED,
            NO_TOOL_LIST,
            READ_NO_LIST,
            RESULT_WORD_TOOL_LIST,
            RESULT_WORD_NOT_CHECKED,
            SENTENCE_LIST,
            SENTENCE_LIST_ONE,
            SENTENCE_OTHER,
            SENTENCE_OTHER_ONE,
            RESULT_WORD_AUTH,
            SENTENCE_UNCHECKED,
            SENTENCE_UNCHECKED_ONE,
            ONE_PAIR,
            SOME_CRITICAL,
            FALLBACK_LEAD,
            UNKNOWN_LEAD,
            NOTHING_TO_FIX,
            NOTHING_FIRST,
            NO_TOOLS,
            CI_SENTENCE,
            SENTENCE_FOUND,
            SENTENCE_CLEAN,
            SENTENCE_CLEAN_ONE,
            RESULT_WORD_AS_CHECKED,
            SENTENCE_AS_CHECKED,
            SENTENCE_NEEDS,
            SENTENCE_NEEDS_ONE,
            CLEAN_LINE,
            THIS_SERVER,
            THIS_SERVER_START,
            NOT_FOUND_TOOLS,
            NOT_FOUND_TOOLS_ONE,
            READ_NONE,
            READ_ONE,
            READ_SAME,
            READ_DIFFERENT,
            READ_NAMES,
            RESULT_WORD_R13,
            *RESULT_WORDS.values(),
            *TITLES.values(),
            *(title for title, _ in GROUPS),
        ]
    )
    return tuple(dict.fromkeys(found))


ALL_WORDING: tuple[str, ...] = _collect_wording()

# ---------------------------------------------------------------- the result types


@dataclass(frozen=True)
class Numbers:
    tools: int
    critical: int
    warnings: int
    info: int


@dataclass(frozen=True)
class RuleResult:
    """One tile: a rule of the fourteen and what became of it.

    `where` is None for a rule that is clean or needs a session.
    """

    id: str
    title: str
    result: Result
    result_word: str
    where: str | None


@dataclass(frozen=True)
class Group:
    title: str
    rules: tuple[RuleResult, ...]


@dataclass(frozen=True)
class Step:
    """One step of Where to start. `served` means `sentence` holds cleaned server text."""

    rule_id: str
    severity: Literal["critical", "warning"]
    heading: str
    chip: str
    sentence: str
    served: bool
    lead: str


@dataclass(frozen=True)
class Text:
    """Cleaned one-line server text in up to three pieces, with a span in the middle.

    The pieces are not escaped. `span` is empty when nothing is to be marked; "\u2026" cut
    marks are part of the pieces.
    """

    before: str = ""
    span: str = ""
    after: str = ""

    @property
    def plain(self) -> str:
        return self.before + self.span + self.after

    @property
    def marked(self) -> bool:
        return bool(self.span)


@dataclass(frozen=True)
class Served:
    """The "as served" cell of a finding.

    kind "description": `text` is the tool's description (None: it has none).
    kind "parameter": `parameter` and `type` name the parameter and `text` is its description
    (None: none); `unknown` is true when the report does not hold the parameter.
    kind "none": the report does not hold the tool.
    """

    kind: Literal["description", "parameter", "none"]
    text: Text | None = None
    parameter: str = ""
    type: str = ""
    unknown: bool = False


@dataclass(frozen=True)
class Row:
    """One finding as a row of its rule's table. `tool` is "The whole surface" for no tool."""

    severity: str
    tool: Text
    seen: str
    fix: str
    served: Served
    whole: bool = False


@dataclass(frozen=True)
class RuleSection:
    """What one rule found: its result, one sentence, the rows and the fix."""

    id: str
    title: str
    result: Result
    result_word: str
    where: str
    whole: bool
    sentence: str
    served: bool
    rows: tuple[Row, ...]
    fix: str
    per_row_fix: bool
    mixed: bool
    matching: tuple[Text, ...] = ()
    others: tuple[Text, ...] = ()


@dataclass(frozen=True)
class ToolFinding:
    rule_id: str
    title: str
    severity: str
    seen: str
    fix: str


@dataclass(frozen=True)
class ToolSection:
    """A tool and its findings; `tool` is None for the whole surface, or for the recorded
    sessions when `recordings` is true.

    `description` is the tool's description as one line cut at `TOOL_LINE_SHOWN` characters (None
    when it has none, and for the whole surface); `held` is false for a tool the report does not
    hold.
    """

    tool: Text | None
    findings: tuple[ToolFinding, ...]
    description: Text | None = None
    held: bool = True
    recordings: bool = False  # the section is for findings about the recorded sessions


@dataclass(frozen=True)
class ReportSummary:
    numbers: Numbers
    numbers_line: str
    sentence: str
    groups: tuple[Group, ...]
    lead: str
    ranked: tuple[Step, ...]
    ci_sentence: str | None
    ci_command: str | None
    clean: bool
    sections: tuple[RuleSection, ...]
    clean_line: str | None
    tool_sections: tuple[ToolSection, ...]
    tools_without_findings: int
    no_findings_line: str | None
    read_sentence: str = ""
    read_names: tuple[str, ...] = ()
    tool_list: bool = True  # false for a run that read recordings and no tool list
    recording_notes: tuple[str, ...] = ()  # the fixed sentences of a run that read recordings

    @property
    def steps(self) -> tuple[Step, ...]:
        return self.ranked[:MAX_STEPS]


# ---------------------------------------------------------------- small helpers


class _RecordingsKey:
    """The key of the part of the report about the recorded sessions. It is a private object,
    so no tool name a server serves, whatever characters it holds, can equal it."""


RECORDING_KEY: Any = _RecordingsKey()

_WHOLE_WITHOUT_ROW = frozenset({"R1", "R2", "R3"})
_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
# the second form is in reports saved before the note said "look like"
_R2_NOTE = re.compile(
    r"([0-9]{1,9}) tools look like reads and ([0-9]{1,9}) looks? like (?:a write|writes)"
)
_R2_OLD_NOTE = re.compile(r"([0-9]{1,9}) read tools? and ([0-9]{1,9}) write tools?")
_R3_NOTE = re.compile(r"([0-9]{1,9}) tools; the budget is ([0-9]{1,9})")
_R8_NOTE = re.compile(
    r"[0-9]{1,9} of [0-9]{1,9} error messages? (?:has|have) fewer than ([0-9]{1,9}) words, "
    r"[0-9]{1,9} of [0-9]{1,9} names? no other tool and no parameter"
    r"(?: \(not known for [0-9]{1,9} of [0-9]{1,9}\))?"
)
_R12_NOTE = re.compile(
    r"([0-9]{1,9}) of ([0-9]{1,9}) sessions; the most calls( passed on)? in one: ([0-9]{1,9}); "
    r"the limit: ([0-9]{1,9})"
)
_R14_NOTE = re.compile(
    r"([0-9]{1,9}) of ([0-9]{1,9}) measured answers?; the largest: ([0-9]{1,9}) bytes; "
    r"the limit: ([0-9]{1,9})"
)
RECORDING_RULES = ("R8", "R12", "R14")
_SILENT_NOTES = ("no when-to-use word", "no words")


def clamp(count: int) -> int:
    """`count` held to the range of a stored number. Python refuses to print an integer of more
    than 4300 digits, and a stored report can hold one; no report holds a count this large."""
    return max(-COUNT_LIMIT, min(COUNT_LIMIT, count))


def _order(rule_id: str) -> tuple[int, str]:
    """A sort key for a rule id by its number (R9 before R10), without turning the digits into
    an int: a stored report may hold an id of thousands of digits, which `int` refuses."""
    digits = rule_id.lstrip("Rr").lstrip("0")
    return len(digits), digits


def shown_name(raw: str | None, capped: bool = False) -> str:
    """A name taken straight from the report, as every format shows it: one line, printable
    characters, cut at `NAME_SHOWN` with a cut mark. The mark is added when the report says the
    name was cut (`capped`) and also when this cut is the one that shortens it, as in a report
    stored before names were cut. Not escaped; empty when nothing printable is left."""
    line = one_line(raw or "", NAME_SHOWN + 1)
    cut = len(line) > NAME_SHOWN
    line = line[:NAME_SHOWN]
    return line + ELLIPSIS if line and (capped or cut) else line


def _num(count: int, capital: bool = False) -> str:
    """One to nine as a word, else numerals."""
    if 1 <= count <= 9:
        word = _WORDS[count]
        return word.capitalize() if capital else word
    return str(count)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _sentence(text: str) -> str:
    """`text` as a sentence: first letter upper case, one full stop at the end."""
    body = text.strip().rstrip(".").rstrip()
    if not body:
        return ""
    return body[0].upper() + body[1:] + "."


def seen_and_fix(found: Finding) -> tuple[str, str]:
    """What a finding saw and what it advises, each cleaned and as a sentence.

    The fix is its own field. What was seen is the message without it and without the ": " or
    "; " before it. A message is never split at a colon. An empty fix gives an empty advice.
    """
    message, fix = found.message, found.fix
    seen = message
    if fix and message.endswith(fix):
        seen = message[: len(message) - len(fix)]
        if seen.endswith((": ", "; ")):
            seen = seen[:-2]
    return (
        _sentence(one_line(seen, MESSAGE_SHOWN)),
        _sentence(one_line(fix, MESSAGE_SHOWN)) if fix else "",
    )


# ---------------------------------------------------------------- served text


def _flatten(
    raw: str, start: int | None, end: int | None, collapse: bool
) -> tuple[str, int | None, int | None]:
    """The cleaned one-line `raw` and where the span [start, end) lands in it.

    With `collapse` every run of white space becomes one space (a description). Without it the
    text is cut to its first line and unprintable characters are dropped (a name), as `one_line`
    does. Nothing here depends on the text being short; it is one pass.
    """
    if not collapse:
        lines = raw.splitlines()
        raw = lines[0] if lines else ""
    if start is not None and end is not None and end > len(raw):
        start = end = None
    out: list[str] = []
    a = b = None
    for index, ch in enumerate(raw):
        if index == start:
            a = len(out)
        if index == end:
            b = len(out)
        if collapse and ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
        elif ch.isprintable():
            out.append(ch)
    if end is not None and end == len(raw) and b is None:
        b = len(out)
    text = "".join(out)
    lead = len(text) - len(text.lstrip(" "))
    body = text.strip(" ")

    def shift(value: int | None) -> int | None:
        return None if value is None else max(0, min(len(body), value - lead))

    return body, shift(a), shift(b)


def _window(full: str, a: int | None, b: int | None, limit: int, capped: bool) -> Text:
    """`full` cut to `limit` characters around the span [a, b), with cut marks."""
    total = len(full)
    if a is None or b is None or a >= b:
        shown = full[:limit]
        return Text(before=shown + (ELLIPSIS if total > limit or capped else ""))
    if b <= limit:
        start = 0
    else:
        length = b - a
        if length >= limit:
            start = a
        else:
            start = max(0, a - (limit - length) // 2)
            if start + limit > total:
                start = max(0, total - limit)
    stop = min(total, start + limit)
    inner_a, inner_b = max(a, start), min(b, stop)
    lead = ELLIPSIS if start > 0 else ""
    trail = ELLIPSIS if stop < total or capped else ""
    return Text(
        before=lead + full[start:inner_a],
        span=full[inner_a:inner_b],
        after=full[inner_b:stop] + trail,
    )


Flat = tuple[str, int | None, int | None]


def _make_text(
    raw: str,
    span: tuple[int, int] | None,
    *,
    collapse: bool,
    limit: int,
    capped: bool,
    cache: dict[tuple, Any] | None = None,
    key: tuple = (),
) -> Text | None:
    """The shown text of `raw` (None when nothing printable is left).

    A span is used only when `0 <= start < end <= len(raw)`; any other offsets are ignored.
    With a `cache`, the cleaned text of one (`key`, span) is worked out once: `key` says which
    string `raw` is (its tool, field and parameter), so the same description is not walked again
    for every finding of its tool.
    """
    start = end = None
    if span is not None and 0 <= span[0] < span[1] <= len(raw):
        start, end = span
    if cache is None:
        full, a, b = _flatten(raw, start, end, collapse)
    else:
        slot = (*key, start, end, collapse)
        flat = cache.get(slot)
        if flat is None:
            flat = cache[slot] = _flatten(raw, start, end, collapse)
        full, a, b = flat
    if not full:
        # A description that was cut to nothing still shows the cut.
        return Text(before=ELLIPSIS) if capped and collapse else None
    return _window(full, a, b, limit, capped)


def _name_text(
    raw: str,
    span: tuple[int, int] | None,
    capped: bool,
    cache: dict[tuple, Any] | None = None,
    key: tuple = (),
) -> Text:
    """A tool name as shown: "-" when nothing printable is left."""
    text = _make_text(
        raw, span, collapse=False, limit=NAME_SHOWN, capped=capped, cache=cache, key=key
    )
    return text if text is not None else Text(before="-")


def _span_of(found: Finding, field: str, parameter: str | None = None) -> tuple[int, int] | None:
    """The first span on the finding's own tool in `field` (and `parameter`)."""
    for item in found.evidence:
        own = item.tool is None or item.tool == found.tool
        if own and item.field == field and item.parameter == parameter and item.end is not None:
            assert item.start is not None
            return item.start, item.end
    return None


def _holds_definitions(tools: "list[ToolReport]") -> bool:
    """False for a report stored before it held definitions: no tool entry has a `description`
    key at all. Ask whether the field was stored, not whether it is empty: a tool really
    without a description is stored with an empty one, and says "No description"."""
    return any("description" in t.model_fields_set for t in tools)


def _parameters(held: "ToolReport", cache: dict[tuple, Any] | None) -> dict[str, "ParameterReport"]:
    """The parameters of a tool by name (the first of a name), worked out once per `summarize`
    call: a tool with many findings would otherwise search its parameters for each one."""
    slot = (id(held), "parameters")
    found = cache.get(slot) if cache is not None else None
    if found is None:
        found = {}
        for parameter in reversed(held.parameters):
            found[parameter.name] = parameter
        if cache is not None:
            cache[slot] = found
    return found


def _served(
    found: Finding,
    tools: dict[str, "ToolReport"],
    defined: bool = True,
    cache: dict[tuple, Any] | None = None,
) -> Served:
    held = tools.get(found.tool) if found.tool is not None else None
    if held is None or not defined:
        return Served("none")
    first = found.evidence[0] if found.evidence else None
    own = first is not None and (first.tool is None or first.tool == found.tool)
    if first is not None and own and first.field == "parameter" and first.parameter is not None:
        name = first.parameter
        kept = _parameters(held, cache).get(name)
        shown = one_line(name, NAME_SHOWN) or "-"
        if kept is None:
            return Served("parameter", None, shown, "", True)
        if "name" in kept.capped:
            shown += ELLIPSIS
        kind = one_line(kept.type or "", NAME_SHOWN)
        if kind and "type" in kept.capped:
            kind += ELLIPSIS
        text = _make_text(
            kept.description,
            _span_of(found, "parameter", name),
            collapse=True,
            limit=DESCRIPTION_SHOWN,
            capped="description" in kept.capped,
            cache=cache,
            key=(found.tool, "parameter", name),
        )
        return Served("parameter", text, shown, kind)
    text = _make_text(
        held.description,
        _span_of(found, "description"),
        collapse=True,
        limit=DESCRIPTION_SHOWN,
        capped="description" in held.capped,
        cache=cache,
        key=(found.tool, "description"),
    )
    return Served("description", text)


# ---------------------------------------------------------------- facts of a rule


@dataclass(frozen=True)
class _Facts:
    rule_id: str
    findings: tuple[Finding, ...]
    main: tuple[Finding, ...]  # critical and warning
    info: tuple[Finding, ...]
    worst: str
    whole: bool
    k: int  # tools the critical and warning findings touch (R1: names that match)
    ki: int
    where: str
    chip: str
    ok: bool  # the numbers its wording needs are known
    r: int = 0
    w: int = 0
    limit: int = 0
    n: int = 0  # the number of tools its wording means
    silent: bool = False
    empty: int = 0
    heading: str = ""  # a heading the evidence chose, over the table's
    passed_on: bool = False  # R12 counted the calls that were passed on to the server


def _pairs_named(found: tuple[Finding, ...]) -> bool:
    """True when every finding of R4 says which other tool it pairs its tool with (an evidence
    item that has a `tool`). A stored report may lack them; then the pairs cannot be turned
    into tools and are counted as pairs."""
    return all(any(e.tool is not None for e in item.evidence) for item in found)


def _touched(found: tuple[Finding, ...]) -> int:
    # Two tools with one name are one name here: the report cannot tell them apart. A pair of
    # them is still two tools, hence the floor of two.
    names: set[str] = set()
    for item in found:
        if item.tool is not None:
            names.add(item.tool)
        names.update(e.tool for e in item.evidence if e.tool is not None)
    return max(2, len(names))


def _count(rule_id: str, found: tuple[Finding, ...], named: bool = True) -> int:
    if rule_id == "R4":
        # Two tools with the same name count once more than the report can show: accepted.
        return _touched(found) if named else len(found)
    if rule_id in ("R5", "R9", "R11"):
        return len(found)
    return len({item.tool for item in found if item.tool is not None})


def _unit(rule_id: str, found: tuple[Finding, ...], count: int, named: bool = True) -> str:
    if rule_id == "R4" and not named:
        return _plural(count, "pair")
    if rule_id == "R4" and len(found) == 1:
        return ONE_PAIR
    return _plural(count, "tool")


def _of_recording(found: tuple[Finding, ...] | list[Finding]) -> bool:
    """True when the findings rest on the recorded sessions (their first evidence item says so)."""
    return all(f.evidence and f.evidence[0].field == "recording" for f in found)


def _notes(found: tuple[Finding, ...]) -> list[str]:
    return [e.note for item in found for e in item.evidence]


def _facts(rule_id: str, found: tuple[Finding, ...], tools: int) -> _Facts:
    main = tuple(f for f in found if f.severity != "info")
    info = tuple(f for f in found if f.severity == "info")
    worst = "critical" if any(f.severity == "critical" for f in found) else main and "warning"
    worst = worst or "info"
    whole = all(f.tool is None for f in found)
    named = rule_id != "R4" or _pairs_named(found)
    k = _count(rule_id, main, named) if main else 0
    ki = _count(rule_id, info, named) if info else 0
    if whole and _of_recording(found):
        where, chip = RECORDINGS, f"{rule_id}, {RECORDINGS_CHIP}"
    elif whole:
        where, chip = WHOLE_SURFACE, f"{rule_id}, {WHOLE_SURFACE_CHIP}"
    else:
        # the result shown beside it is the worst one, so a mix says how many have it
        critical = tuple(f for f in main if f.severity == "critical")
        c = _count(rule_id, critical, named) if critical else 0
        split = SOME_CRITICAL.format(c=c) if 0 < c < k else ""
        if main and info:
            where = f"{_unit(rule_id, main, k, named)}{split}, {ki} info"
        elif main:
            where = _unit(rule_id, main, k, named) + split
        else:
            where = _unit(rule_id, info, ki, named)
        chip = f"{rule_id}, {_unit(rule_id, main, k, named)}{split}" if main else ""
    facts = _Facts(
        rule_id, found, main, info, worst, whole, k, ki, where, chip, ok=True, n=tools,
        empty=sum(f.severity == "critical" for f in found),
    )  # fmt: skip
    return _specific(facts, found)


def _specific(facts: _Facts, found: tuple[Finding, ...]) -> _Facts:
    """`facts` with the numbers the rule's own wording needs, or `ok` false when they are lost."""
    rule_id = facts.rule_id
    values: dict[str, object] = {}
    if rule_id == "R1":
        names = sum(e.field == "name" for f in found for e in f.evidence)
        values = {"k": names, "ok": names > 0}
    elif rule_id == "R2":
        match = None
        for note in _notes(found):
            match = _R2_NOTE.fullmatch(note) or _R2_OLD_NOTE.fullmatch(note)
            if match:
                break
        values = {"r": int(match[1]), "w": int(match[2]), "ok": True} if match else {"ok": False}
    elif rule_id == "R3":
        match = None
        for note in _notes(found):
            match = _R3_NOTE.fullmatch(note)
            if match:
                break
        values = (
            {"n": int(match[1]), "limit": int(match[2]), "ok": True} if match else {"ok": False}
        )
    elif rule_id in RECORDING_RULES:
        values = _recorded_values(rule_id, facts, found)
    elif rule_id == "R5":
        silent = bool(facts.main) and all(
            any(any(s in e.note for s in _SILENT_NOTES) for e in f.evidence) for f in facts.main
        )
        values = {"silent": silent}
    elif rule_id == "R4":
        values = {"ok": _pairs_named(found)}
    elif rule_id == "R6":
        values = {"heading": _r6_heading(facts.main)}
    elif rule_id not in WORDING:
        values = {"ok": False}
    return _replace(facts, values)


def _recorded_values(rule_id: str, facts: _Facts, found: tuple[Finding, ...]) -> dict[str, object]:
    """The numbers the wording of R8, R12 or R14 needs, read from the notes of its evidence."""
    pattern = {"R8": _R8_NOTE, "R12": _R12_NOTE, "R14": _R14_NOTE}[rule_id]
    match = None
    for note in _notes(found):
        match = pattern.fullmatch(note)
        if match:
            break
    if match is None:
        return {"ok": False}
    if rule_id == "R12":
        over, total, most, limit = (int(match[n]) for n in (1, 2, 4, 5))
        numbers = {"k": over, "n": total, "r": most, "limit": limit}
        return {**numbers, "passed_on": match[3] is not None, "ok": True}
    if rule_id == "R14":
        return {"limit": int(match[4]), "ok": True}
    return {"k": facts.ki, "limit": int(match[1]), "ok": True}


def _r6_heading(main: tuple[Finding, ...]) -> str:
    """The step heading for R6 from what its critical and warning findings were about.

    The rule writes a `required` item for a count of required parameters and a `parameter` item
    for a free-form object. A finding with neither (a stored report without evidence) leaves
    the heading that covers both.
    """
    kinds = {e.field for f in main for e in f.evidence[:1]}
    if all(f.evidence for f in main):
        if kinds == {"required"}:
            return R6_HEADING_REQUIRED
        if kinds == {"parameter"}:
            return R6_HEADING_OBJECTS
    return R6_HEADING_BOTH


def _replace(facts: _Facts, values: dict[str, object]) -> _Facts:
    data = {f.name: getattr(facts, f.name) for f in fields(facts)}
    data.update(values)
    return _Facts(**data)


def _title(rule_id: str) -> str:
    return TITLES.get(rule_id, rule_id)


def _single(facts: _Facts) -> bool:
    return facts.w == 1 if facts.rule_id == "R2" else facts.k == 1


def _format_args(facts: _Facts, server_mid: str, server_start: str) -> dict[str, str]:
    return {
        "k": str(facts.k),
        "K": _num(facts.k, True),
        "n": str(facts.n),
        "N": _num(facts.n),
        "r": str(facts.r),
        "R": _num(facts.r),
        "w": str(facts.w),
        "W": _num(facts.w),
        "limit": str(facts.limit),
        "calls": "tool call" if facts.limit == 1 else "tool calls",
        "bytes": "byte" if facts.limit == 1 else "bytes",
        "words": str(MIN_WORDS),
        "s": server_mid,
        "S": server_start,
    }


def _first_seen(facts: _Facts) -> str:
    seen, fix = seen_and_fix(facts.findings[0])
    return seen or fix


def _all_empty(facts: _Facts) -> bool:
    """True for R5 when every description it counts is empty."""
    return facts.rule_id == "R5" and facts.k > 0 and facts.empty == facts.k


def _row(facts: _Facts) -> Wording:
    return R12_PASSED_ON if facts.passed_on else WORDING[facts.rule_id]


def _step_sentence(facts: _Facts, args: dict[str, str]) -> tuple[str, bool]:
    """The step sentence of a rule and whether it holds cleaned server text."""
    if not facts.ok:
        return _first_seen(facts), True
    row = _row(facts)
    if _all_empty(facts):
        # an empty description says nothing at all, so the sentence on when to use it is not added
        return (R5_ALL_EMPTY_ONE if facts.k == 1 else R5_ALL_EMPTY).format(**args) + ".", False
    text = (row.sentence_one if _single(facts) else row.sentence).format(**args)
    if facts.rule_id == "R5" and facts.silent:
        text += " " + (R5_IT_DOES_NOT if facts.k == 1 else R5_NONE_SAYS_WHEN)
    return text, False


def _make_step(facts: _Facts, tools: int, server: str | None) -> Step:
    mid = server if server is not None else THIS_SERVER
    start = server if server is not None else THIS_SERVER_START
    args = _format_args(facts, mid, start)
    sentence, served = _step_sentence(facts, args)
    if not facts.ok:
        heading = _title(facts.rule_id)
        known = facts.rule_id in TITLES
        lead = (FALLBACK_LEAD if known else UNKNOWN_LEAD).format(id=facts.rule_id, title=heading)
    else:
        row = _row(facts)
        heading = facts.heading or (row.heading_one if _single(facts) else row.heading)
        heading = heading.format(**args)
        if _all_empty(facts):
            row = replace(
                row, lead=R5_LEAD_EMPTY, lead_one=R5_LEAD_EMPTY_ONE, lead_only=R5_LEAD_EMPTY_ONLY
            )
        if tools == 1 and facts.rule_id not in RECORDING_RULES:
            template = row.lead_only
        else:
            template = row.lead_one if _single(facts) else row.lead
        lead = template.format(**args)
    severity: Literal["critical", "warning"] = (
        "critical" if facts.worst == "critical" else "warning"
    )
    return Step(facts.rule_id, severity, heading, facts.chip, sentence, served, lead)


def _section_sentence(facts: _Facts) -> tuple[str, bool]:
    if not facts.ok:
        return _first_seen(facts), True
    rule_id = facts.rule_id
    if rule_id == "R4" and len(facts.findings) == 1:
        return R4_ONE_PAIR, False
    row = _row(facts)
    args = _format_args(facts, "", "")
    if rule_id == "R5":
        return _r5_section(facts), False
    return (row.section_one if _single(facts) else row.section).format(**args), False


def _r5_section(facts: _Facts) -> str:
    k, e, i = facts.k, facts.empty, facts.ki
    words = str(MIN_WORDS)
    parts: list[str] = []
    if k:
        if e == k:
            main = (R5_ALL_EMPTY_ONE if k == 1 else R5_ALL_EMPTY).format(k=k)
        else:
            main = (R5_UNDER_ONE if k == 1 else R5_UNDER).format(k=k, words=words)
            if e:
                main += R5_SOME_EMPTY.format(e=e)
        parts.append(main + ".")
    if i:
        if k:
            more = R5_MORE_ONE if i == 1 else R5_MORE
        else:
            more = R5_ONLY_INFO_ONE if i == 1 else R5_ONLY_INFO
        parts.append(more.format(i=i) + ".")
    return " ".join(parts)


# ---------------------------------------------------------------- summarize


def read_list(report: "Report", listed: int) -> tuple[str, tuple[str, ...]]:
    """The sentence of "What was read" and the names it lists, the same for every format.

    The names are the distinct ones as they are shown (cleaned, cut, "-" for nothing printable),
    in the order the server lists them: names that print alike are one, since the report cannot
    tell them apart. `listed` is the number of tools the server listed, repeats included.
    """
    if not report.tools:
        return READ_NONE, ()
    shown = tuple(
        dict.fromkeys(shown_name(tool.name, "name" in tool.capped) or "-" for tool in report.tools)
    )
    tools = max(listed, len(report.tools))
    if len(shown) == 1:
        sentence = READ_ONE if tools == 1 else READ_SAME.format(n=tools)
    elif len(shown) < tools:
        sentence = READ_DIFFERENT.format(k=len(shown))
    else:
        sentence = READ_NAMES.format(k=len(shown))
    return sentence, shown


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0] + "."
    return ", ".join(parts[:-1]) + ", and " + parts[-1] + "."


def _ids_line(ids: list[str]) -> str:
    listed = ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + " and " + ids[-1]
    return CLEAN_LINE.format(ids=listed)


def summarize(report: "Report", *, server: str | None = None) -> ReportSummary:
    """Everything a renderer shows about `report`, worked out once.

    `server` is the server's name as the caller formats it for its output (escaped for its
    format), used inside the lead sentences; None or empty means there is no printable name and
    the lead says "this server".
    """
    server = server or None
    tools = clamp(report.summary.tools)
    held = {t.name: t for t in report.tools}
    order = {name: index for index, name in enumerate(held)}
    defined = _holds_definitions(report.tools)
    flat: dict[tuple, Any] = {}  # cleaned text by (tool, field, span), for this call only

    grouped: dict[str, list[Finding]] = {}
    for found in report.findings:
        grouped.setdefault(found.rule, []).append(found)
    facts = {rule_id: _facts(rule_id, tuple(fs), tools) for rule_id, fs in grouped.items()}
    recorded = report.recordings
    ran = REGISTERED if recorded is None else frozenset(recorded.rules_run)
    listed = recorded is None or recorded.tool_list_read

    # the fourteen tiles
    groups: list[Group] = []
    counts = {"found": 0, "clean": 0, "needs": 0, "list": 0, "unchecked": 0, "other": 0}
    clean_ids: list[str] = []
    in_part = {r8.NOT_IN_FULL, r8.DID_NOT_SEE, r8.DID_NOT_SEE_FILES}
    as_checked = False
    for title, ids in GROUPS:
        tiles: list[RuleResult] = []
        for rule_id in ids:
            f = facts.get(rule_id)
            result: Result
            word: str | None = None
            if f is not None:
                result = f.worst
                counts["found"] += 1
            elif rule_id in ran:
                result = "clean"
                if rule_id == "R8" and recorded is not None and in_part & set(recorded.notes):
                    as_checked = True
                    word = RESULT_WORD_AS_CHECKED
                else:
                    counts["clean"] += 1
                    clean_ids.append(rule_id)
            else:
                result = "needs"
                if not listed and rule_id in REGISTERED:
                    counts["list"] += 1
                    word = RESULT_WORD_TOOL_LIST
                elif recorded is not None and rule_id in RECORDING_RULES:
                    counts["unchecked"] += 1
                    word = RESULT_WORD_NOT_CHECKED
                elif recorded is not None:
                    counts["other"] += 1
                    word = RESULT_WORD_AUTH if rule_id == "R10" else None
                else:
                    counts["needs"] += 1
            word = RESULT_WORD_R13 if result == "needs" and rule_id == "R13" else word
            tiles.append(
                RuleResult(
                    rule_id,
                    _title(rule_id),
                    result,
                    word or RESULT_WORDS[result],
                    f.where if f is not None else None,
                )
            )
        groups.append(Group(title, tuple(tiles)))
    parts = []
    if counts["found"]:
        parts.append(SENTENCE_FOUND.format(a=counts["found"]))
    if counts["clean"]:
        row = SENTENCE_CLEAN_ONE if counts["clean"] == 1 else SENTENCE_CLEAN
        parts.append(row.format(b=counts["clean"]))
    if as_checked:
        parts.append(SENTENCE_AS_CHECKED)
    for key, many, one in (
        ("needs", SENTENCE_NEEDS, SENTENCE_NEEDS_ONE),
        ("list", SENTENCE_LIST, SENTENCE_LIST_ONE),
        ("other", SENTENCE_OTHER, SENTENCE_OTHER_ONE),
        ("unchecked", SENTENCE_UNCHECKED, SENTENCE_UNCHECKED_ONE),
    ):
        if counts[key]:
            parts.append((one if counts[key] == 1 else many).format(c=counts[key]))
    sentence = _join(parts) if parts else ""

    # the steps
    candidates = [f for f in facts.values() if f.main]
    candidates.sort(
        key=lambda f: (
            f.worst != "critical",
            0 if f.whole else -f.k,
            _order(f.rule_id),
        )
    )
    ranked = tuple(_make_step(f, tools, server) for f in candidates)
    ci_sentence = ci_command = None
    if ranked:
        lead = ranked[0].lead
    elif not report.findings:
        if recorded is not None and not listed:
            lead = NO_TOOL_LIST
        elif tools == 0 and recorded is not None:
            lead = NO_TOOLS_RECORDED
        elif tools == 0:
            lead = NO_TOOLS
        else:
            lead, ci_sentence, ci_command = NOTHING_TO_FIX, CI_SENTENCE, CI_COMMAND
    else:
        lead = NOTHING_FIRST

    # the part for each rule that found something
    names: dict[str, Text] = {}

    def tool_text(raw: str) -> Text:
        cached = names.get(raw)
        if cached is None:
            known = held.get(raw)
            names[raw] = cached = _name_text(
                raw, None, known is not None and "name" in known.capped
            )
        return cached

    appearance: dict[str, int] = {}
    for found in report.findings:
        if found.tool is not None and found.tool not in held:
            appearance.setdefault(found.tool, len(held) + len(appearance))

    def tool_index(raw: str | None) -> int:
        if raw is None:
            return -1
        return order[raw] if raw in order else appearance[raw]

    def row_of(found: Finding) -> Row:
        seen, fix = seen_and_fix(found)
        if found.tool is None:
            label = RECORDINGS if _of_recording([found]) else WHOLE_SURFACE
            return Row(found.severity, Text(before=label), seen, fix, Served("none"), True)
        known = held.get(found.tool)
        if known is None:
            name = tool_text(found.tool)
        else:
            name = _name_text(
                known.name,
                _span_of(found, "name"),
                "name" in known.capped,
                flat,
                (found.tool, "name"),
            )
        return Row(found.severity, name, seen, fix, _served(found, held, defined, flat))

    sections: list[RuleSection] = []
    ids = [r for r in CATALOG_IDS if r in facts]
    ids += sorted((r for r in facts if r not in CATALOG_IDS), key=_order)
    for rule_id in ids:
        f = facts[rule_id]
        sentence_text, served = _section_sentence(f)
        ordered = sorted(
            enumerate(f.findings),
            key=lambda pair: (
                SEVERITY_ORDER.index(pair[1].severity),
                tool_index(pair[1].tool),
                pair[0],
            ),
        )
        findings = [found for _, found in ordered]
        # One finding for the tool list as a whole needs no table, for R1, R2 and R3: their
        # sentence says it all. Any other rule keeps its row, whose message is what it saw.
        bare = f.whole and len(findings) == 1 and rule_id in _WHOLE_WITHOUT_ROW
        rows = () if bare else tuple(row_of(found) for found in findings)
        raw_fixes = {found.fix for found in findings}
        per_row = len(raw_fixes) > 1
        shared = "" if per_row else seen_and_fix(findings[0])[1]
        matching: tuple[Text, ...] = ()
        others: tuple[Text, ...] = ()
        if rule_id == "R1":
            named = list(
                dict.fromkeys(
                    e.tool
                    for found in findings
                    for e in found.evidence
                    if e.field == "name" and e.tool is not None
                )
            )
            matching = tuple(tool_text(name) for name in named)
            chosen = set(named)
            others = tuple(tool_text(name) for name in held if name not in chosen)
        result = f.worst
        sections.append(
            RuleSection(
                id=rule_id,
                title=_title(rule_id),
                result=result,  # type: ignore[arg-type]
                result_word=RESULT_WORDS[result],
                where=f.where,
                whole=f.whole,
                sentence=sentence_text,
                served=served,
                rows=rows,
                fix=shared,
                per_row_fix=per_row,
                mixed=len({found.severity for found in findings}) > 1,
                matching=matching,
                others=others,
            )
        )

    # the part for each tool
    by_tool: dict[str | None, list[tuple[int, int, int, Finding]]] = {}
    for index, found in enumerate(report.findings):
        key = RECORDING_KEY if found.tool is None and _of_recording([found]) else found.tool
        by_tool.setdefault(key, []).append(
            (SEVERITY_ORDER.index(found.severity), _order(found.rule), index, found)
        )
    tool_sections: list[ToolSection] = []
    sequence: list[str | None] = []
    if None in by_tool:
        sequence.append(None)
    if RECORDING_KEY in by_tool:
        sequence.append(RECORDING_KEY)
    sequence += [name for name in held if name in by_tool]
    sequence += [
        name for name in by_tool if name is not None and name != RECORDING_KEY and name not in held
    ]
    for name in sequence:
        entries = sorted(by_tool[name], key=lambda e: e[:3])
        items = []
        for _, _, _, found in entries:
            seen, fix = seen_and_fix(found)
            items.append(ToolFinding(found.rule, _title(found.rule), found.severity, seen, fix))
        known = held.get(name) if name is not None and name != RECORDING_KEY else None
        line = None
        if known is not None and defined:
            line = _make_text(
                known.description,
                None,
                collapse=True,
                limit=TOOL_LINE_SHOWN,
                capped="description" in known.capped,
                cache=flat,
                key=(name, "description"),
            )
        tool_sections.append(
            ToolSection(
                None if name is None or name == RECORDING_KEY else tool_text(name),
                tuple(items),
                line,
                name is None or name == RECORDING_KEY or (known is not None and defined),
                name == RECORDING_KEY,
            )
        )
    without = sum(1 for name in held if name not in by_tool)
    line = None
    if without:
        line = (NOT_FOUND_TOOLS_ONE if without == 1 else NOT_FOUND_TOOLS).format(c=without)

    read = read_list(report, tools)
    summary = report.summary
    numbers = Numbers(tools, clamp(summary.critical), clamp(summary.warning), clamp(summary.info))
    counted = f"{numbers.critical} critical, {_plural(numbers.warnings, 'warning')}"
    numbers_line = (
        (f"{_plural(numbers.tools, 'tool')}, " if listed else "")
        + counted
        + (f", {numbers.info} info" if numbers.info else "")
        + "."
    )
    if not listed:
        read = (READ_NO_LIST, ())
    return ReportSummary(
        numbers=numbers,
        numbers_line=numbers_line,
        sentence=sentence,
        groups=tuple(groups),
        lead=lead,
        ranked=ranked,
        ci_sentence=ci_sentence,
        ci_command=ci_command,
        clean=not report.findings,
        sections=tuple(sections),
        clean_line=_ids_line(clean_ids) if clean_ids else None,
        tool_sections=tuple(tool_sections),
        tools_without_findings=without,
        no_findings_line=line,
        read_sentence=read[0],
        read_names=read[1],
        tool_list=listed,
        recording_notes=tuple(recorded.notes) if recorded is not None else (),
    )
