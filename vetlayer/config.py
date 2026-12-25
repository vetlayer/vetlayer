"""The proxy's config file, `<dir>/config.toml`, where `<dir>` is the proxy's `--dir`.

The format has one table and two keys, and nothing else is accepted:

    [record]
    keep = ["list_products:args.status", "*:args.limit"]   # allowlist entries, see below
    max_file_mb = 64                                       # the size cap of one session file

The file decides only what is kept in the recording and the size cap. It does not name the
upstream: the upstream command comes from `--stdio` alone, and a file with an `[upstream]`
table, whatever it holds, is refused.

Defaults. Without the file, or for a table or key the file leaves out: an empty allowlist
(every value is redacted), and a cap of 64 MiB per session file.

`keep` holds at most 1,000 entries of the form `<tool>:<path>`, the form `Allowlist.parse`
reads: the tool is a tool name or `*`, the path is `args.<key>...`, `result.<key>...` or
`error.message`. `max_file_mb` is an integer from 1 to 1024 (a boolean or a float is refused).

Strictness. The file is refused, and the proxy stops with exit code 2 before it starts the
upstream or records anything, even when `--stdio` is given, for an `[upstream]` table, an
unknown table or key, a table that is not a table, a value of the wrong type or outside its
range, a `keep` entry that `Allowlist.parse` refuses, invalid TOML, bytes that are not UTF-8,
a file over 64 KiB, a path that is not a regular file (it is opened without blocking, so a
FIFO is opened and refused from `fstat` without a byte being read), and a file that cannot be
read. A `keep` entry with white space at either end or
a control character is refused too, since it could never match. A symlink to a regular file is
read. A missing file is not an error. The proxy never writes the file and never changes its
mode.

Whoever can write `<dir>/config.toml` chooses the keep list, which decides which values are
kept in the local recording, and the size cap. `<dir>` defaults to `.vetlayer` in the working
directory, so a proxy started in a folder someone else prepared reads their file; it never
runs a command from it.

There is no key that turns redaction off: what is not in `keep` is never written.

Refusals are the fixed sentences of `CONFIG_ERRORS`. They may name the tables and keys of
this format, the `[upstream]` table and `--stdio`, the words `config.toml`, and the position of
a `keep` entry counted from 0. They never repeat a value from the file, the file's path, a word
of the command line, or the text of an exception, because a TOML error quotes the file.
"""

import errno
import os
import stat
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from vetlayer.record import Allowlist

__all__ = [
    "CONFIG_ERRORS",
    "DEFAULT_MAX_FILE_BYTES",
    "MAX_CONFIG_BYTES",
    "MAX_KEEP",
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

_PREFIX = "vetlayer proxy: "
_KEEP_FORM = "is not of the form <tool>:args.<key>, <tool>:result.<key> or <tool>:error.message."

CONFIG_ERRORS: Final = {
    "unreadable": _PREFIX + "config.toml cannot be read.",
    "not_regular": _PREFIX + "config.toml is not a regular file.",
    "too_large": _PREFIX + "config.toml is over 64 KiB.",
    "not_utf8": _PREFIX + "config.toml is not valid UTF-8.",
    "bad_toml": _PREFIX + "config.toml is not valid TOML.",
    "unknown_table": _PREFIX
    + "config.toml has a table or key that is not known; the only table is [record].",
    "upstream_table": _PREFIX
    + "config.toml: the upstream command is given with --stdio; [upstream] is not a table of "
    "this file.",
    "record_not_table": _PREFIX + "config.toml: record must be a table.",
    "unknown_record_key": _PREFIX
    + "config.toml: [record] has a key that is not known; the keys are keep and max_file_mb.",
    "keep_type": _PREFIX + "config.toml: [record] keep must be an array of strings.",
    "keep_many": _PREFIX + f"config.toml: [record] keep holds more than {MAX_KEEP} entries.",
    "keep_entry": _PREFIX + "config.toml: [record] keep entry {0} " + _KEEP_FORM,
    "max_file_mb": _PREFIX
    + "config.toml: [record] max_file_mb must be a whole number from 1 to 1024.",
}


class ConfigError(Exception):
    """The config file is refused. The message is a fixed sentence picked by `key`."""

    def __init__(self, key: str, position: int | None = None) -> None:
        sentence = CONFIG_ERRORS[key]
        super().__init__(sentence.format(position) if position is not None else sentence)
        self.key = key


@dataclass(frozen=True)
class Config:
    """What the proxy reads at start-up: the allowlist and the cap."""

    allowlist: Allowlist = Allowlist.empty()
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES


def load_config(directory: Path) -> Config:
    """Read `<directory>/config.toml`; raises only `ConfigError`, and never writes anything."""
    try:
        text = _read(Path(directory) / FILE_NAME)
        return _build(text) if text is not None else Config()
    except ConfigError:
        raise
    except Exception:
        raise ConfigError("unreadable") from None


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
    try:
        document = tomllib.loads(text)
    except Exception:
        raise ConfigError("bad_toml") from None
    if "upstream" in document:
        raise ConfigError("upstream_table")
    if not set(document) <= {"record"}:
        raise ConfigError("unknown_table")
    record = _record(document)
    return Config(
        allowlist=_keep(record),
        max_file_bytes=_max_file_bytes(record),
    )


def _record(document: dict) -> dict:
    table = document.get("record", {})
    if type(table) is not dict:
        raise ConfigError("record_not_table")
    if not set(table) <= {"keep", "max_file_mb"}:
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


def _max_file_bytes(record: dict) -> int:
    if "max_file_mb" not in record:
        return DEFAULT_MAX_FILE_BYTES
    megabytes = record["max_file_mb"]
    if type(megabytes) is not int or not 1 <= megabytes <= 1024:
        raise ConfigError("max_file_mb")
    return megabytes * MIB
