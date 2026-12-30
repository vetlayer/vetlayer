"""The proxy's config file, `<dir>/config.toml`, where `<dir>` is the proxy's `--dir`.

The format has two tables, and nothing else is accepted:

    [record]
    keep = ["list_products:args.status", "*:args.limit"]   # allowlist entries, see below
    max_file_mb = 64                                       # the size cap of one session file
    # max_total_mb = 10240                                 # of all of them; over HTTP only

    [guard]
    tools = ["delete_ticket", "post_tickets"]       # the guarded tools, by their exact names
    expires_s = 300                                 # how long a confirmation token lasts
    max_calls = 200                                 # the most tool calls one session forwards
    token_param = "confirm_token"                   # the argument a token is carried in
    # require_recording = true                      # no guarded call unrecorded; over HTTP only

    [guard.proposal]
    delete_ticket = "Delete ticket {ticket_id}"     # tool = the template of its proposal

    [guard.idempotency]
    post_tickets = "idempotency_key"                # tool = a parameter a confirmed call gets

The file decides what is kept in the recording, the size caps, and what is guarded. It does not
name the upstream: the upstream command comes from `--stdio` alone, and a file with an
`[upstream]` table, whatever it holds, is refused.

Defaults. Without the file, or for a table or key the file leaves out: an empty allowlist (every
value is redacted), a cap of 64 MiB per session file, over HTTP one of 10240 MiB for all of them,
and no guard. A `[guard]` table that leaves a key out has no guarded tools, tokens that last 300
seconds, no cap on calls, the token parameter `confirm_token`, no templates, no idempotency
parameters, and goes on while nothing is recorded.

`keep` holds at most 1,000 entries of the form `<tool>:<path>`, the form `Allowlist.parse`
reads: the tool is a tool name or `*`, the path is `args.<key>...`, `result.<key>...` or
`error.message`. `max_file_mb` is an integer from 1 to 1024 (a boolean or a float is refused).

Room. Recordings grow with use, and VetLayer deletes none of them: whoever runs it needs a plan
for how long to keep them, and removes old ones themselves. `max_total_mb`, an integer from 1 to
1048576, is the most that the files in `<dir>/sessions` may have together, those of earlier runs
and of other proxies too, for a proxy over HTTP to record: at that size it stops recording and
goes on relaying (see "Room" in `vetlayer.proxy.http_trail`). The stdio proxy does not keep to
such a total yet, so it does not start with a file that sets one. Files of recordings that have
ended can be removed from `sessions` at any time.

The guard. The guard is on when the file has a `[guard]` table, also when `tools` is empty or
left out; it is off without the table, and nothing but the table turns it on. What the
settings mean is in `vetlayer.guard`. A tool whose name has a character outside printable ASCII
cannot be called while the guard is on, unless it is guarded by exactly that name. `tools` holds
at most 1,000 names, each 1 to 200 characters, none twice. A name is compared exactly, so the file
must show the name that is guarded: a name with white space at either end, or with a control or
invisible character, is refused. Those characters are the ones a proposal shows replaced, and
`vetlayer.guard.cannot_be_shown` is the one definition of both: every character whose Unicode
category starts with `C` (controls, format characters such as zero-width characters and
directional overrides, private use, unassigned), the line and paragraph separators, and the
characters of other categories that show as nothing or as a blank, such as the Hangul fillers,
the variation selectors and the blank Braille pattern. A letter of another script that looks like
a Latin one is not refused: `d<U+0435>lete_ticket`, with a Cyrillic letter for the first `e`, guards
the tool of exactly that name, and `delete_ticket`, the tool a person reads there, passes unguarded
and without a refusal. Only `vetlayer report` shows a sign of it, for a session with a recorded
tool list: its section 9 counts the name among those no list names, with `?` for the letter
(`\\u0435` in JSON); a search of the file for characters outside ASCII finds
the letter, unless it is written as an escape, which a person sees. A space inside a name is part of
the name. The list has no wildcard: an entry that is `*`, which in `keep` stands for every tool, is
refused. `expires_s` is an integer from 30 to 3600 and `max_calls` an integer from 1 to
1,000,000,000 (a boolean or a float is refused for both). A proxy over HTTP does not start with a
file that sets `max_calls`: it counts the calls of one session, and over HTTP there is no one
session to count for. `require_recording` is `true` or `false` and nothing else. With `true`, a
confirmed call goes to the server only once its request is in a recording and on the disk, and a
call is held only once its request is in one; one that cannot be recorded is refused (see "When a
guarded call has to be recorded" in `vetlayer.proxy.http_trail`). That works over HTTP only: the
stdio proxy does not start with a file that sets it to `true`, for there one thread carries all
lines of the client in order, and a call that waits for the disk would hold up the reads behind
it. `token_param` is 1 to 64 of `A-Z`, `a-z`,
`0-9` and `_`, and is neither `__proto__` nor `json_class`. A key of `[guard.proposal]` and of
`[guard.idempotency]` is one of `tools`. A template is at most 2,000 characters of text and `{name}`
placeholders, as `vetlayer.guard.is_template` reads it: any other brace (`{}`, `{{`, `{a.b}`,
`{a[0]}`, `{a!r}`, `{a:>10}`, a brace alone) is refused. An idempotency parameter is a name of 1 to
200 characters without a control or invisible character and without white space at either end, is
none of `__proto__`, `<<` and `json_class`, and is neither the token parameter nor a look-alike of
it (`vetlayer.guard.looks_like` says what looks alike). Those three names are keys some servers read
as a change to an object rather than as a name (`vetlayer.guard.changes_objects`): the guard writes
an idempotency parameter as a key into a confirmed call, and refuses every confirmation that carries
a token under such a key. With a `[guard]` table, a `keep` entry whose path starts at `args.<key>`,
for any tool or `*`, is refused when `<key>` is the token parameter or a look-alike of it; without
the table `keep` is read as above.

`load_config` gives the guard's settings in `Config.guard`, and `vetlayer proxy` hands them to
the relay, which enforces them: see "With the guard on" in `vetlayer.proxy.stdio`. A `[guard]`
table that is refused stops the proxy as every refusal below does, so a file that asks for a
guard never gets a relay without one.

Requiring the guard. With `--require-guard`, the proxy also stops, with exit code 2 and before
it starts the upstream or records anything, when there is no file, when the file has no
`[guard]` table, and when `[guard]` lists no tools, whatever else it sets. A file that is refused
for what it holds is refused with the sentence for that. With a tool in the list the option
changes nothing. It requires that some tool is guarded, not which one.

The proxy stops too where the option is a word of the value of `--dir` or of the `--stdio`
command, since it would require nothing there: `--stdio "server --require-guard"` never starts.
A space or a tab separates words, and so does a line end in the `--stdio` command that no quotes
or backslash keep. A word with other white space in it, such as a no-break space or a line end
that is kept, is read whole and in its parts, each without the characters that cannot be shown.
The option is not seen, and requires nothing, in a longer word that is kept together by, for
example:

- Quotes or a backslash in the `--stdio` command, which keep a space or a tab inside the word, as
  in `sh -c 'server --require-guard'`.
- A character that shows as a blank and is not white space, such as U+3164.

Strictness. The file is refused, and the proxy stops with exit code 2 before it starts the
upstream or records anything, even when `--stdio` is given, for an `[upstream]` table, an
unknown table or key, a table that is not a table, a value of the wrong type or outside its
range, a `keep` entry that `Allowlist.parse` refuses, a `[guard]` table that is not as
described above, invalid TOML, a line separator that TOML does not read as one (see below),
bytes that are not UTF-8, a file over 64 KiB, a path that is not a regular file (it is opened
without blocking, so a FIFO is opened and refused from `fstat` without a byte being read), and
a file that cannot be read. A `keep` entry with white space at either end or a control
character is refused too, since it could never match. A symlink to a regular file is read. A
missing file is not an error, unless `--require-guard` is given. The proxy never writes the file
and never changes its mode.

A file that holds U+0085, U+2028 or U+2029 as the character itself, anywhere, with or without
a `[guard]` table, is refused before it is parsed. `str.splitlines` and many editors end a
line at these and TOML does not, so a `[guard]` header after one stands on a line of its own
for a reader and inside a comment for TOML: such a file cannot be read one way. Written as an
escape inside a string (`"\\u2028"`), each is a character of that string like any other.

Whoever can write `<dir>/config.toml` chooses the keep list, which decides which values are
kept in the local recording, the size caps, and what is guarded: removing the `[guard]` table,
or the file, turns the guard off, unless `--require-guard` is given (see "Requiring the guard").
`<dir>` defaults to `.vetlayer` in the working directory, so a proxy started in another folder
reads another file, and one started in a folder someone else prepared reads their file; it never
runs a command from it.

There is no key that turns redaction off. An argument value, a structured result value and an error
message are written only where `keep` names them. Some other text of the client, the server or this
file is written without a `keep` entry, such as tool names, declared property names and the names
and versions of the client and the server; the docstring of `vetlayer.record` lists all of it.

Refusals are the fixed sentences of `CONFIG_ERRORS`, for the `[guard]` table of
`GUARD_CONFIG_ERRORS`, and for a guard that is required and missing of `REQUIRE_GUARD_ERRORS`.
They may name the tables and keys of this format, the `[upstream]` table, the options `--stdio`,
`--dir` and `--require-guard`, the words `config.toml`, and the position, counted from 0, of a
`keep` entry or of a `tools` entry. They never repeat a value from the file (a tool name, a
template and a parameter name are values, also where they are keys of a table), the file's path,
the value of an option, or the text of an exception, because a TOML error quotes the file.
"""

import errno
import os
import re
import stat
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from vetlayer.guard import (
    MAX_EXPIRES_S,
    MAX_FOLDED,
    MIN_EXPIRES_S,
    GuardConfig,
    cannot_be_shown,
    changes_objects,
    is_template,
    looks_like,
)
from vetlayer.record import Allowlist

__all__ = [
    "CONFIG_ERRORS",
    "DEFAULT_MAX_FILE_BYTES",
    "DEFAULT_MAX_TOTAL_BYTES",
    "GUARD_CONFIG_ERRORS",
    "MAX_CONFIG_BYTES",
    "MAX_KEEP",
    "REQUIRE_GUARD_ERRORS",
    "Config",
    "ConfigError",
    "load_config",
]

# What `open` reports for a file that is not a regular one: a socket, a device without a reader.
_SPECIAL_FILE = {errno.ENXIO, errno.ENODEV, errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", -1)}

FILE_NAME = "config.toml"
MAX_CONFIG_BYTES = 64 * 1024
MAX_KEEP = 1000
MIB = 1024 * 1024
DEFAULT_MAX_FILE_BYTES = 64 * MIB
DEFAULT_MAX_TOTAL_BYTES = 10240 * MIB  # over HTTP; `Config` has None for it

MAX_GUARD_TOOLS = 1000
MAX_TOOL_NAME = 200
MAX_TEMPLATE = 2000
MAX_PARAMETER_NAME = 200
MAX_CALLS_LIMIT = 1_000_000_000
DEFAULT_EXPIRES_S = 300
DEFAULT_TOKEN_PARAM = "confirm_token"

_GUARD_KEYS = frozenset(
    {
        "tools",
        "expires_s",
        "max_calls",
        "require_recording",
        "token_param",
        "proposal",
        "idempotency",
    }
)
_TOKEN_PARAM = re.compile(r"[A-Za-z0-9_]{1,64}")

# What `str.splitlines` and many editors break a line at and TOML does not: to TOML, a table
# header after one of these is part of a comment.
_LINE_SEPARATORS = ("\u0085", "\u2028", "\u2029")

_PREFIX = "vetlayer proxy: "
_KEEP_FORM = "is not of the form <tool>:args.<key>, <tool>:result.<key> or <tool>:error.message."

CONFIG_ERRORS: Final = {
    "unreadable": _PREFIX + "config.toml cannot be read.",
    "not_regular": _PREFIX + "config.toml is not a regular file.",
    "too_large": _PREFIX + "config.toml is over 64 KiB.",
    "not_utf8": _PREFIX + "config.toml is not valid UTF-8.",
    "bad_toml": _PREFIX + "config.toml is not valid TOML.",
    "unknown_table": _PREFIX
    + "config.toml has a table or key that is not known; the tables are [record] and [guard].",
    "upstream_table": _PREFIX
    + "config.toml: the upstream command is given with --stdio; [upstream] is not a table of "
    "this file.",
    "record_not_table": _PREFIX + "config.toml: record must be a table.",
    "unknown_record_key": _PREFIX
    + "config.toml: [record] has a key that is not known; the keys are keep, max_file_mb "
    "and max_total_mb.",
    "keep_type": _PREFIX + "config.toml: [record] keep must be an array of strings.",
    "keep_many": _PREFIX + f"config.toml: [record] keep holds more than {MAX_KEEP} entries.",
    "keep_entry": _PREFIX + "config.toml: [record] keep entry {0} " + _KEEP_FORM,
    "max_file_mb": _PREFIX
    + "config.toml: [record] max_file_mb must be a whole number from 1 to 1024.",
    "max_total_mb": _PREFIX
    + "config.toml: [record] max_total_mb must be a whole number from 1 to 1048576.",
    # These two are for the command: `load_config` does not know which form of the proxy asks.
    "max_total_mb_stdio": _PREFIX
    + "config.toml: [record] max_total_mb works over HTTP only, not yet with --stdio; nothing "
    "was started.",
    "require_recording_stdio": _PREFIX
    + "config.toml: [guard] require_recording works over HTTP only, not yet with --stdio; nothing "
    "was started.",
}

_FILE = _PREFIX + "config.toml: "

GUARD_CONFIG_ERRORS: Final = {
    "guard_not_table": _FILE + "guard must be a table.",
    "unknown_guard_key": _FILE
    + "[guard] has a key that is not known; the keys are tools, expires_s, max_calls, "
    "token_param, require_recording, proposal and idempotency.",
    "tools_type": _FILE + "[guard] tools must be an array of strings.",
    "tools_many": _FILE + f"[guard] tools holds more than {MAX_GUARD_TOOLS} entries.",
    "tools_entry": _FILE
    + f"[guard] tools entry {{0}} is not a tool name of 1 to {MAX_TOOL_NAME} characters "
    "without a control or invisible character and without white space at either end.",
    "tools_repeat": _FILE + "[guard] tools entry {0} repeats an earlier entry.",
    "tools_star": _FILE
    + "[guard] tools entry {0} is *; the guard list holds exact tool names and has no wildcard.",
    "expires_s": _FILE
    + f"[guard] expires_s must be a whole number from {MIN_EXPIRES_S} to {MAX_EXPIRES_S}.",
    "max_calls": _FILE + f"[guard] max_calls must be a whole number from 1 to {MAX_CALLS_LIMIT}.",
    "token_param": _FILE
    + "[guard] token_param must be 1 to 64 of the characters A-Z, a-z, 0-9 and underscore.",
    "token_param_changing": _FILE
    + "[guard] token_param must not be __proto__ or json_class: some servers read such a key as "
    "a change to an object, not as a name. Give it another name.",
    "require_recording": _FILE + "[guard] require_recording must be true or false.",
    "proposal_not_table": _FILE + "[guard] proposal must be a table.",
    "proposal_tool": _FILE + "[guard.proposal] has a key that is not an entry of [guard] tools.",
    "proposal_template": _FILE
    + f"[guard.proposal] has a value that is not a template: a string of at most {MAX_TEMPLATE} "
    "characters whose only braces are {name} placeholders.",
    "idempotency_not_table": _FILE + "[guard] idempotency must be a table.",
    "idempotency_tool": _FILE
    + "[guard.idempotency] has a key that is not an entry of [guard] tools.",
    "idempotency_name": _FILE
    + "[guard.idempotency] has a value that is not a parameter name: a string of 1 to "
    f"{MAX_PARAMETER_NAME} characters without a control or invisible character and without white "
    "space at either end.",
    "idempotency_token_param": _FILE
    + "[guard.idempotency] has a value that is the token parameter or looks like it.",
    "idempotency_changing": _FILE
    + "[guard.idempotency] has a value that is __proto__, << or json_class: some servers read "
    "such a key as a change to an object, not as a name. Remove that entry or name another "
    "parameter.",
    "keep_token_param": _FILE
    + "[record] keep entry {0} names the token parameter of [guard] or a name that looks "
    f"like it, is longer than {MAX_FOLDED} characters, or has a character VetLayer does not "
    "know.",
    "line_separator": _PREFIX
    + "config.toml has a line separator that TOML does not read as the end of a line "
    "(U+0085, U+2028 or U+2029); remove it, or write it as an escape inside a string.",
}

_REQUIRED = _PREFIX + "--require-guard is given and "

REQUIRE_GUARD_ERRORS: Final = {
    "require_guard_no_file": _REQUIRED + "there is no config.toml in the --dir folder.",
    "require_guard_no_table": _REQUIRED + "config.toml has no [guard] table.",
    "require_guard_no_tools": _REQUIRED + "[guard] in config.toml lists no tools.",
}

_SENTENCES = {**CONFIG_ERRORS, **GUARD_CONFIG_ERRORS, **REQUIRE_GUARD_ERRORS}


class ConfigError(Exception):
    """The config is refused. The message is a fixed sentence picked by `key` from
    `CONFIG_ERRORS`, `GUARD_CONFIG_ERRORS` or `REQUIRE_GUARD_ERRORS`, with `position` written
    where it has a `{0}`."""

    def __init__(self, key: str, position: int | None = None) -> None:
        sentence = _SENTENCES[key]
        if position is not None:
            sentence = sentence.replace("{0}", str(position))
        super().__init__(sentence)
        self.key = key


@dataclass(frozen=True)
class Config:
    """What the proxy reads at start-up: the allowlist, the caps, and what the guard is set up
    with. `guard` is None when the file has no `[guard]` table: the guard is off.
    `max_total_bytes` is None when the file does not set it. `require_recording` is for the relay
    over HTTP: the guard itself knows nothing of recordings."""

    allowlist: Allowlist = Allowlist.empty()
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    guard: GuardConfig | None = None
    max_total_bytes: int | None = None
    require_recording: bool = False


def load_config(directory: Path, *, require_guard: bool = False) -> Config:
    """Read `<directory>/config.toml`; raises only `ConfigError`, and never writes anything.

    With `require_guard`, a config that guards no tool is refused too, after every refusal of
    the file itself."""
    try:
        text = _read(Path(directory) / FILE_NAME)
        if text is None and require_guard:
            raise ConfigError("require_guard_no_file")
        config = _build(text) if text is not None else Config()
        if require_guard:
            _require_guard(config)
        return config
    except ConfigError:
        raise
    except Exception:
        raise ConfigError("unreadable") from None


def _require_guard(config: Config) -> None:
    if config.guard is None:
        raise ConfigError("require_guard_no_table")
    if not config.guard.tools:
        raise ConfigError("require_guard_no_tools")


def _read(path: Path) -> str | None:
    """The file's text, or None when there is no file; the descriptor is checked, not the path."""
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        if os.path.islink(path):
            raise ConfigError("unreadable") from None
        return None
    except OSError as exc:
        if exc.errno in _SPECIAL_FILE:
            raise ConfigError("not_regular") from None
        raise ConfigError("unreadable") from None
    try:
        status = os.fstat(descriptor)
        if not stat.S_ISREG(status.st_mode):
            raise ConfigError("not_regular")
        if status.st_size > MAX_CONFIG_BYTES:
            raise ConfigError("too_large")
        data = b""
        while len(data) <= MAX_CONFIG_BYTES:
            chunk = os.read(descriptor, MAX_CONFIG_BYTES + 1 - len(data))
            if not chunk:
                break
            data += chunk
    except OSError:
        raise ConfigError("unreadable") from None
    finally:
        os.close(descriptor)
    if len(data) > MAX_CONFIG_BYTES:
        raise ConfigError("too_large")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError("not_utf8") from None


def _build(text: str) -> Config:
    if any(separator in text for separator in _LINE_SEPARATORS):
        raise ConfigError("line_separator")
    try:
        document = tomllib.loads(text)
    except Exception:
        raise ConfigError("bad_toml") from None
    if "upstream" in document:
        raise ConfigError("upstream_table")
    if not set(document) <= {"record", "guard"}:
        raise ConfigError("unknown_table")
    record = _record(document)
    return Config(
        allowlist=_keep(record),
        max_file_bytes=_megabytes(record, "max_file_mb", 1024) or DEFAULT_MAX_FILE_BYTES,
        max_total_bytes=_megabytes(record, "max_total_mb", 1024 * 1024),
        guard=_guard(document, record),
        require_recording=document.get("guard", {}).get("require_recording", False),
    )


def _record(document: dict) -> dict:
    table = document.get("record", {})
    if type(table) is not dict:
        raise ConfigError("record_not_table")
    if not set(table) <= {"keep", "max_file_mb", "max_total_mb"}:
        raise ConfigError("unknown_record_key")
    return table


def _keep(record: dict) -> Allowlist:
    if "keep" not in record:
        return Allowlist.empty()
    keep = record["keep"]
    if type(keep) is not list:
        raise ConfigError("keep_type")
    if len(keep) > MAX_KEEP:
        raise ConfigError("keep_many")
    if any(type(entry) is not str for entry in keep):
        raise ConfigError("keep_type")
    for position, entry in enumerate(keep):
        if entry != entry.strip() or any(unicodedata.category(c) == "Cc" for c in entry):
            raise ConfigError("keep_entry", position)
        try:
            Allowlist.parse([entry])
        except ValueError:
            raise ConfigError("keep_entry", position) from None
    return Allowlist.parse(keep)


def _megabytes(record: dict, key: str, most: int) -> int | None:
    """The bytes that a key sets, or None when the file does not set it."""
    if key not in record:
        return None
    megabytes = record[key]
    if type(megabytes) is not int or not 1 <= megabytes <= most:
        raise ConfigError(key)
    return megabytes * MIB


def _guard(document: dict, record: dict) -> GuardConfig | None:
    """What `[guard]` sets the guard up with, or None when the file has no such table.

    Everything `GuardConfig` refuses is refused here first, with a sentence of this module.
    """
    if "guard" not in document:
        return None
    table = document["guard"]
    if type(table) is not dict:
        raise ConfigError("guard_not_table")
    if not set(table) <= _GUARD_KEYS:
        raise ConfigError("unknown_guard_key")
    tools = _guard_tools(table)
    expires_s = _expires_s(table)
    max_calls = _max_calls(table)
    if type(table.get("require_recording", False)) is not bool:
        raise ConfigError("require_recording")
    token_param = _token_param(table)
    proposals = _proposals(table, tools)
    idempotency = _idempotency(table, tools, token_param)
    _keep_token_param(record, token_param)
    return GuardConfig(
        tools=tools,
        expires_s=expires_s,
        max_calls=max_calls,
        token_param=token_param,
        proposals=proposals,
        idempotency=idempotency,
    )


def _unseen(text: str) -> bool:
    """True when `text` holds a control or invisible character: one that a person
    `cannot_be_shown`, which is one that a proposal shows replaced."""
    return any(cannot_be_shown(char) for char in text)


def _guard_tools(table: dict) -> frozenset[str]:
    if "tools" not in table:
        return frozenset()
    tools = table["tools"]
    if type(tools) is not list:
        raise ConfigError("tools_type")
    if len(tools) > MAX_GUARD_TOOLS:
        raise ConfigError("tools_many")
    if any(type(name) is not str for name in tools):
        raise ConfigError("tools_type")
    seen: set[str] = set()
    for position, name in enumerate(tools):
        if not 1 <= len(name) <= MAX_TOOL_NAME or name != name.strip() or _unseen(name):
            raise ConfigError("tools_entry", position)
        if name == "*":
            raise ConfigError("tools_star", position)
        if name in seen:
            raise ConfigError("tools_repeat", position)
        seen.add(name)
    return frozenset(seen)


def _expires_s(table: dict) -> int:
    if "expires_s" not in table:
        return DEFAULT_EXPIRES_S
    seconds = table["expires_s"]
    if type(seconds) is not int or not MIN_EXPIRES_S <= seconds <= MAX_EXPIRES_S:
        raise ConfigError("expires_s")
    return seconds


def _max_calls(table: dict) -> int | None:
    if "max_calls" not in table:
        return None
    calls = table["max_calls"]
    if type(calls) is not int or not 1 <= calls <= MAX_CALLS_LIMIT:
        raise ConfigError("max_calls")
    return calls


def _token_param(table: dict) -> str:
    if "token_param" not in table:
        return DEFAULT_TOKEN_PARAM
    name = table["token_param"]
    if type(name) is not str or _TOKEN_PARAM.fullmatch(name) is None:
        raise ConfigError("token_param")
    if changes_objects({name: None}):
        raise ConfigError("token_param_changing")
    return name


def _proposals(table: dict, tools: frozenset[str]) -> dict[str, str]:
    templates = table.get("proposal", {})
    if type(templates) is not dict:
        raise ConfigError("proposal_not_table")
    for tool, template in templates.items():
        if tool not in tools:
            raise ConfigError("proposal_tool")
        if type(template) is not str or len(template) > MAX_TEMPLATE or not is_template(template):
            raise ConfigError("proposal_template")
    return dict(templates)


def _idempotency(table: dict, tools: frozenset[str], token_param: str) -> dict[str, str]:
    names = table.get("idempotency", {})
    if type(names) is not dict:
        raise ConfigError("idempotency_not_table")
    for tool, name in names.items():
        if tool not in tools:
            raise ConfigError("idempotency_tool")
        if type(name) is not str or not 1 <= len(name) <= MAX_PARAMETER_NAME or _unseen(name):
            raise ConfigError("idempotency_name")
        if changes_objects({name: None}):
            raise ConfigError("idempotency_changing")
        if looks_like(name, token_param):
            raise ConfigError("idempotency_token_param")
        if name != name.strip():
            raise ConfigError("idempotency_name")
    return dict(names)


def _keep_token_param(record: dict, token_param: str) -> None:
    """Refuse a `keep` entry whose path starts at the argument that carries the token, or at
    an argument whose name looks like it to the guard. Every entry has been read by `_keep`
    before."""
    for position, entry in enumerate(record.get("keep", [])):
        for _, path in Allowlist.parse([entry]).entries:
            if path[0] == "args" and looks_like(path[1], token_param):
                raise ConfigError("keep_token_param", position)
