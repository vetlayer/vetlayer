"""Lint many servers over streamable HTTP and keep a small record of each result.

The servers file names each server and, optionally, the environment variable that holds its
bearer token; it never holds a credential. Each server that answers gets its report and a
summary row, and with `save_tool_lists` also the tool list as served; every
server gets one summary row. Nothing from a request is stored, and nothing is sent anywhere but
to the listed servers.
"""

import contextlib
import csv
import heapq
import io
import math
import os
import re
import tempfile
import time
import unicodedata
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from os import PathLike
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx2
import yaml

from vetlayer import __version__
from vetlayer.echo import repeats
from vetlayer.render import Report, build_report
from vetlayer.report_json import report_json
from vetlayer.rules import Finding, run
from vetlayer.rules.evidence import write_evidence
from vetlayer.rules.words import write_indicator_span
from vetlayer.surface import Surface, SurfaceError, _check_url, read_url, surface_json

# Servers in flight at once, tries per server beyond the first (made only after a failure to
# connect, never after a timeout), the wait for one try, and the pause before a retry. A domain
# has one connection at a time, and `DOMAIN_PAUSE_S` seconds pass between the end of one and the
# start of the next.
CONCURRENCY = 4
MAX_RETRIES = 1
TIMEOUT_S = 15.0
RETRY_PAUSE_S = 2.0
DOMAIN_PAUSE_S = 1.0

# After `OUTAGE_STREAK` results in a row that never reached their server (the error kinds
# `CONNECTION_KINDS`), the scan checks this machine's own connection: a name lookup and a TCP
# connection to `CHECK_PORT` of each of `CHECK_HOSTS`, `CHECK_TIMEOUT_S` seconds each at most,
# nothing sent after the handshake. These two public hosts are never in a servers list.
OUTAGE_STREAK = 20
CONNECTION_KINDS = frozenset({"unreachable", "timeout"})
CHECK_HOSTS = ("one.one.one.one", "dns.google")
CHECK_PORT = 443
CHECK_TIMEOUT_S = 5.0

# One progress line goes out every `PROGRESS_EVERY` results of a run, and one at its end.
PROGRESS_EVERY = 500
STATUSES = ("ok", "auth_required", "unreachable", "compressed", "error")

CSV_COLUMNS = (
    "server",
    "url",
    "status",
    "tools",
    "critical",
    "warning",
    "info",
    "worst_rule",
    "linted_at",
    "tools_with_hints",
    "r9_annotation",
    "r9_words",
    "r11_annotation",
    "r11_words",
    "directory",
    "message",
)
UNEXPECTED_MESSAGE = "Unexpected failure while linting this server."
AUTH_MESSAGE_NO_KEY = (
    "The server wants credentials (HTTP 401 or 403); set header_env on this entry to the name "
    "of an environment variable that holds a key."
)
AUTH_MESSAGE_KEY_REFUSED = (
    "The server refused the key from this entry's header_env variable (HTTP 401 or 403)."
)
ECHOED_KEY_MESSAGE = (
    "The server's reply repeats the key from this entry's header_env variable; "
    "nothing was written for this server."
)
_STATUS_OF_KIND = {
    "auth": "auth_required",
    "unreachable": "unreachable",
    "timeout": "unreachable",
    "stalled": "unreachable",
    "compressed": "compressed",
    "error": "error",
}
_HINT_KEYS = ("readOnlyHint", "destructiveHint")
_UNKNOWN_WORD = "?"
UNSENDABLE_MESSAGE = (
    "The value of this entry's header_env variable cannot be sent as an HTTP header."
)
_SENDABLE = re.compile(r"[\x20-\x7e]+")

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ENTRY_KEYS = ("name", "url", "header_env")
_UNSAFE = re.compile(r"[^a-z0-9._-]")
_MAX_DIRECTORY = 100
_DIRECTORY_COLUMN = CSV_COLUMNS.index("directory")


class ScanFileError(Exception):
    """The servers file cannot be used. The message is one line and never holds a file value."""


@dataclass(frozen=True)
class Entry:
    """One server of the servers file. `index` counts from 1, in file order."""

    index: int
    name: str
    url: str
    header_env: str | None = None


# --- the servers file ---------------------------------------------------------------------------


def load_servers(path: str | PathLike[str]) -> list[Entry]:
    """Read and check the whole servers file; nothing is requested from any server here.

    Messages name the entry number and the key at fault, never a value.
    """
    document = _parse_yaml(Path(path))
    if not isinstance(document, dict) or set(document) != {"servers"}:
        raise ScanFileError("The servers file must be a mapping with one key, `servers`.")
    servers = document["servers"]
    if not isinstance(servers, list):
        raise ScanFileError("`servers` must be a list of entries.")
    entries = [_entry(number, raw) for number, raw in enumerate(servers, start=1)]
    _refuse_duplicate_urls(entries)
    return entries


def _parse_yaml(path: Path) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise ScanFileError(
            "Could not read the servers file; check the --servers path and that it is UTF-8 text."
        ) from None
    try:
        return yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError, ValueError):
        raise ScanFileError("The servers file is not valid YAML.") from None


def _entry(number: int, raw: object) -> Entry:
    if not isinstance(raw, dict):
        raise ScanFileError(
            f"Entry {number} of `servers` must be a mapping with `name`, `url` and "
            "optionally `header_env`."
        )
    if not set(raw) <= set(_ENTRY_KEYS):
        raise ScanFileError(
            f"Entry {number} has a key other than `name`, `url` and `header_env`; "
            "a credential cannot be written into the file."
        )
    name, url, header_env = raw.get("name"), raw.get("url"), raw.get("header_env")
    if not isinstance(name, str) or not name.strip():
        raise ScanFileError(f"Entry {number}: `name` must be a non-empty string.")
    if not isinstance(url, str):
        raise ScanFileError(f"Entry {number}: `url` must be a string.")
    try:
        _check_url(url)
    except SurfaceError:
        raise ScanFileError(
            f"Entry {number}: `url` must start with http:// or https:// and name a host."
        ) from None
    if "@" in urlsplit(url).netloc or "?" in url or "#" in url:
        raise ScanFileError(f"Entry {number}: a URL here has no userinfo, query or fragment.")
    if "header_env" in raw and (
        not isinstance(header_env, str) or not _ENV_NAME.fullmatch(header_env)
    ):
        raise ScanFileError(
            f"Entry {number}: `header_env` must be the name of an environment variable "
            "(letters, digits and underscores, not starting with a digit), not its value."
        )
    return Entry(number, name, url, header_env)


def server_key(url: str) -> tuple[str, str, int | None, str]:
    """What identifies a URL: scheme, host and path as the HTTP client will send them, and the
    port unless it is the default.

    Host and path come from `httpx2.URL`, so spellings the client turns into one request are
    one key (letter case, `bücher` and its `xn--` form, a dot written as `。`, `/a/../x` and
    `/x`). A URL it cannot read keeps the plain `urlsplit` reading.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port
    if port == {"http": 80, "https": 443}[scheme]:
        port = None
    try:
        parsed = httpx2.URL(url)
        host = parsed.host.lower()
        path = parsed.raw_path.split(b"?", 1)[0].decode("ascii")
    except (ValueError, httpx2.InvalidURL):
        host, path = (parts.hostname or "").lower(), parts.path or "/"
    return scheme, host, port, path


def url_identity(url: str) -> object:
    """What names a server in a summary row: its `server_key`, or the text when it has none."""
    try:
        return server_key(url)
    except (ValueError, KeyError):
        return url


def _refuse_duplicate_urls(entries: Sequence[Entry]) -> None:
    first: dict[tuple[str, str, int | None, str], int] = {}
    for entry in entries:
        key = server_key(entry.url)
        if key in first:
            raise ScanFileError(
                f"Entries {first[key]} and {entry.index} have the same `url`; "
                "list each server once."
            )
        first[key] = entry.index


# --- directory names ----------------------------------------------------------------------------


def directory_names(urls: Sequence[str]) -> list[str]:
    """One directory name per URL, in order, computed from the whole list.

    A name is the URL's host, lowercased, plus `_<port>` for an explicit port. When two URLs
    share a name, each of them gets `<name>_<path>` instead, and any names still shared get a
    numeric suffix in list order. Every name is a single path component of `[a-z0-9._-]`, at
    most 100 characters, never empty, `.` or `..`, and never starting with a dot.
    """
    names = [_host_label(url) for url in urls]
    shared = {name for name, count in Counter(names).items() if count > 1}
    names = [
        _cap(f"{name}_{_slug(_path_of(url).lstrip('/') or 'root')}") if name in shared else name
        for name, url in zip(names, urls, strict=True)
    ]
    return _number_the_rest(names)


def _host_label(url: str) -> str:
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        host, port = "", None
    return _cap(_slug(host + (f"_{port}" if port is not None else "")))


def _path_of(url: str) -> str:
    try:
        return urlsplit(url).path
    except ValueError:
        return ""


def _slug(text: str) -> str:
    """`text` lowercased with every character outside `[a-z0-9._-]` made `_`, no leading dot."""
    safe = _UNSAFE.sub("_", text.lower())
    stripped = safe.lstrip(".")
    return ("_" * (len(safe) - len(stripped)) + stripped) or "_"


def _cap(name: str) -> str:
    return name[:_MAX_DIRECTORY]


def _number_the_rest(names: list[str]) -> list[str]:
    """Give every name that two entries still share a `_<n>` suffix, in list order."""
    counts = Counter(names)
    taken = {name for name, count in counts.items() if count == 1}
    result = list(names)
    seen: Counter[str] = Counter()
    for position, name in enumerate(names):
        if counts[name] == 1:
            continue
        while True:
            seen[name] += 1
            suffix = f"_{seen[name]}"
            candidate = name[: _MAX_DIRECTORY - len(suffix)] + suffix
            if candidate not in taken:
                break
        taken.add(candidate)
        result[position] = candidate
    return result


# --- one server -----------------------------------------------------------------------------------


class ScanOutputError(Exception):
    """The output directory or the summary file cannot be used; the message echoes no path."""


class ConnectionDownError(Exception):
    """The scan stopped because this machine's own connection is down.

    `added` is the number of rows this run added before the streak that was taken back, and
    `taken_back` the number of rows of that streak, which were removed from `summary.csv`.
    """

    def __init__(self, added: int, taken_back: int) -> None:
        super().__init__("The connection of this machine is down.")
        self.added = added
        self.taken_back = taken_back


@dataclass(frozen=True)
class Outcome:
    """What linting one server gave; the files and the row are made from it."""

    status: str
    message: str = ""
    report_text: str = ""
    tools_list_text: str = ""
    columns: Mapping[str, str] | None = None
    kind: str = ""


@dataclass(frozen=True)
class Result:
    """A finished server: its entry, status and the summary row that was written."""

    entry: Entry
    status: str
    row: Mapping[str, str]


def _user_agent() -> str:
    return f"vetlayer-scan/{__version__} (+https://vetlayer.dev)"


def _key_of(entry: Entry, environ: Mapping[str, str]) -> str:
    """The key this entry sends: the value of its `header_env` variable, stripped of surrounding
    whitespace. It is empty when the entry names no variable or the variable is unset or blank.
    """
    return (environ.get(entry.header_env, "") if entry.header_env else "").strip()


def domain_of(url: str) -> str:
    """The domain a URL is paced under: the last two labels of its host, lowercased.

    The host is the one the HTTP client connects to, in the client's own normal form, so
    `BÜCHER.example`, `xn--bcher-kva.example` and `api。shop。example` are read as the host they
    reach.

    `api.shop.example.com` is `example.com`. A host of one label, or an IP address literal in
    any form `urlsplit` accepts (a last label that is all digits or starts with `0x` is taken
    for one), is its own domain as written, lowercased; the port is not part of it. This groups
    more than a registrable-domain list would, since every `co.uk` host is one domain, which
    only makes the scan slower for such hosts and never less polite.
    """
    try:
        host = httpx2.URL(url).host.lower()
    except (ValueError, httpx2.InvalidURL):
        try:
            host = urlsplit(url).hostname or ""
        except ValueError:
            return ""
    host = host.removesuffix(".")
    labels = host.split(".")
    last = labels[-1]
    if ":" in host or len(labels) == 1 or last.isdigit() or last.startswith("0x"):
        return host
    return ".".join(labels[-2:])


def _headers(entry: Entry, environ: Mapping[str, str]) -> list[tuple[str, str]]:
    """The User-Agent, and a bearer token when `header_env` names a variable that is set.

    The value is stripped of surrounding whitespace; a value that is empty then counts as unset.
    A value that is not printable ASCII cannot be sent, and is refused before any request.
    """
    headers = [("User-Agent", _user_agent())]
    value = _key_of(entry, environ)
    if value:
        if not _SENDABLE.fullmatch(value):
            raise SurfaceError(UNSENDABLE_MESSAGE)
        headers.append(("Authorization", f"Bearer {value}"))
    return headers


async def _read(
    entry: Entry,
    environ: Mapping[str, str],
    timeout_s: float,
    max_retries: int,
    pause_s: float,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> Surface:
    """Read the surface, trying again after a failure to connect, at most `max_retries` times.

    A server that did not answer in time is not tried again, nor is any other failure.
    """
    headers = _headers(entry, environ)
    for attempt in range(max_retries + 1):
        try:
            return await read_url(entry.url, headers=headers, timeout_s=timeout_s)
        except SurfaceError as exc:
            if exc.kind != "unreachable" or attempt == max_retries:
                raise
        await (sleep or anyio.sleep)(pause_s)
    raise AssertionError("unreachable")  # pragma: no cover


def _lint_surface(surface: Surface) -> tuple[Report, list[Finding]]:
    """The report of a surface and the raw findings it was built from."""
    findings = run(surface)
    return build_report(surface, findings), findings


def _has_hint(tool_annotations: object) -> bool:
    return isinstance(tool_annotations, dict) and any(
        isinstance(tool_annotations.get(key), bool) for key in _HINT_KEYS
    )


def _write_word(surface: Surface, found: Finding) -> str:
    """The list word behind a finding's first evidence item, or `?` when none can be derived.

    The word is that of the first tool the finding names whose write indicator gives exactly the
    item (field, span and word), so a same-named tool that was not the one flagged is never read.
    """
    item = found.evidence[0] if found.evidence else None
    if item is None or item.start is None or item.end is None:
        return _UNKNOWN_WORD
    for tool in surface.tools:
        if tool.name != found.tool:
            continue
        indicator = write_indicator_span(tool.name, tool.description, tool.annotations)
        if indicator and write_evidence(*indicator) == item:
            return indicator[0]
    return _UNKNOWN_WORD


def _write_counts(surface: Surface, findings: Sequence[Finding], rule: str) -> tuple[str, str]:
    """The number of annotation indicators and the other words as `word:count;...`.

    Both are read from the first evidence item of each finding of `rule`.
    """
    ours = [found for found in findings if found.rule == rule]
    annotations = sum(
        1 for found in ours if found.evidence and found.evidence[0].field == "annotations"
    )
    words = Counter(
        _write_word(surface, found)
        for found in ours
        if not (found.evidence and found.evidence[0].field == "annotations")
    )
    return str(annotations), ";".join(f"{word}:{words[word]}" for word in sorted(words))


def _columns(surface: Surface, report: Report, findings: Sequence[Finding]) -> dict[str, str]:
    """The summary columns: counts from the report, the write columns from the raw findings."""
    summary = report.summary
    r9_annotation, r9_words = _write_counts(surface, findings, "R9")
    r11_annotation, r11_words = _write_counts(surface, findings, "R11")
    return {
        "tools": str(summary.tools),
        "critical": str(summary.critical),
        "warning": str(summary.warning),
        "info": str(summary.info),
        "worst_rule": report.findings[0].rule if report.findings else "",
        "tools_with_hints": str(sum(_has_hint(tool.annotations) for tool in surface.tools)),
        "r9_annotation": r9_annotation,
        "r9_words": r9_words,
        "r11_annotation": r11_annotation,
        "r11_words": r11_words,
    }


def _ok(surface: Surface, served: str, save_tool_lists: bool) -> Outcome:
    """The outcome of a surface that was read. `served` is `surface_json(surface)`."""
    report, findings = _lint_surface(surface)
    return Outcome(
        "ok",
        report_text=report_json(report),
        tools_list_text=served if save_tool_lists else "",
        columns=_columns(surface, report, findings),
    )


def _repeats_key(outcome: Outcome, served: str, key: str) -> bool:
    """Whether the server repeats `key` in what it served or in any text that would be written.

    `served` is the surface as `surface_json` writes it, so it holds every name, title,
    description, schema and annotation the server sent; the texts to be written, the row's
    message among them, are searched too, because a finding quotes the surface in its own
    words. The rule is `echo.repeats`: the whole key or any 12 characters in a row of it, as sent
    or as JSON writes it; a copy that is encoded or altered is not caught. A very short key
    matches almost any server, which is then refused rather than written.
    """
    return repeats(
        key,
        served,
        outcome.message,
        outcome.report_text,
        outcome.tools_list_text,
        *(outcome.columns or {}).values(),
    )


async def _lint_entry(
    entry: Entry,
    environ: Mapping[str, str],
    timeout_s: float,
    max_retries: int,
    pause_s: float,
    save_tool_lists: bool,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> Outcome:
    """Lint one server. A failure of any kind becomes an outcome with a fixed message.

    No outcome carries the key the entry sent, in its message or anywhere else: one that does
    is replaced by `ECHOED_KEY_MESSAGE`.
    """
    key = _key_of(entry, environ)
    served = ""
    try:
        surface = await _read(entry, environ, timeout_s, max_retries, pause_s, sleep)
        served = surface_json(surface) if save_tool_lists or key else ""
        outcome = _ok(surface, served, save_tool_lists)
    except SurfaceError as exc:
        if exc.kind == "auth":
            sent = any(name == "Authorization" for name, _ in _headers(entry, environ))
            outcome = Outcome(
                "auth_required",
                message=AUTH_MESSAGE_KEY_REFUSED if sent else AUTH_MESSAGE_NO_KEY,
                kind=exc.kind,
            )
        else:
            outcome = Outcome(_STATUS_OF_KIND[exc.kind], message=str(exc), kind=exc.kind)
    except Exception:
        # The exception text is dropped: it can quote the server or the request.
        outcome = Outcome("error", message=UNEXPECTED_MESSAGE, kind="error")
    if _repeats_key(outcome, served, key):
        return Outcome("error", message=ECHOED_KEY_MESSAGE, kind="error")
    return outcome


async def connection_is_up(
    hosts: Sequence[str] = CHECK_HOSTS,
    port: int = CHECK_PORT,
    timeout_s: float = CHECK_TIMEOUT_S,
) -> bool:
    """Whether this machine can reach the network: a TCP connection to one of `hosts` works.

    Each host gets a name lookup and a connection to `port`, `timeout_s` seconds at most, and
    the connection is closed at once, with nothing sent; a failure to close counts as no
    answer. The first host that connects makes it up; it is down when none does.
    """
    for host in hosts:
        try:
            with anyio.fail_after(timeout_s):
                stream = await anyio.connect_tcp(host, port)
            await stream.aclose()
        except Exception:
            continue
        return True
    return False


# --- the output ---------------------------------------------------------------------------------


def cell(text: str) -> str:
    """Text for a spreadsheet cell: one clean line, and no formula start.

    Control, format and line or paragraph separator characters become spaces, runs of
    whitespace collapse to one space and both ends are stripped; only then does a leading
    `=`, `+`, `-` or `@` get a `'` in front.
    """
    if text.isascii() and text.isprintable():
        spaced = text
    else:
        spaced = "".join(
            " " if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char for char in text
        )
    clean = " ".join(spaced.split())
    return "'" + clean if clean[:1] in ("=", "+", "-", "@") else clean


REFUSED_MESSAGE = (
    "The output directory already holds results; run the same command with --resume to go on "
    "from them, or use a new --out directory."
)


@dataclass(frozen=True)
class Existing:
    """What an earlier run left in the summary: the servers it has a row for (as `url_identity`
    gives them) and the directories those rows name.
    """

    urls: frozenset[object] = frozenset()
    directories: frozenset[str] = frozenset()


def prepare_output(out_dir: Path, resume: bool = False) -> Existing:
    """Make the output directory and the summary file, and read what an earlier run left.

    A summary with another header is refused. A summary that already holds a result row is
    refused unless `resume` is set; with it, a last row that was cut short (no end of line, the
    wrong number of columns or an open quote) is dropped from the file and every complete row
    stays as it was. A missing, empty or header-only summary is a fresh start either way.
    """
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        summary = out_dir / "summary.csv"
        if summary.exists() and summary.stat().st_size > 0:
            return _read_summary(summary, resume)
        with open(summary, "w", encoding="utf-8", newline="") as handle:
            csv.writer(handle, lineterminator="\n").writerow(CSV_COLUMNS)
        return Existing()
    except (OSError, UnicodeDecodeError, csv.Error):
        raise ScanOutputError(
            "Could not create or read the output directory; check the --out path."
        ) from None


def _records(text: str) -> list[tuple[list[str], int, bool]]:
    """Each CSV record of `text` with the byte offset where it ends and whether it is whole."""
    stream = io.StringIO(text, newline="")
    records: list[tuple[list[str], int, bool]] = []
    position = end_byte = 0
    for fields in csv.reader(stream):
        end = stream.tell()
        chunk = text[position:end]
        position = end
        end_byte += len(chunk.encode("utf-8"))
        records.append((fields, end_byte, chunk.endswith("\n") and chunk.count('"') % 2 == 0))
    return records


def _read_summary(summary: Path, resume: bool) -> Existing:
    data = summary.read_bytes()
    # Bytes after the last end of line are a row that was cut short, or the header alone;
    # they are read leniently so that a cut inside a multi-byte character cannot raise.
    whole = data[: data.rfind(b"\n") + 1]
    tail = data[len(whole) :]
    records = _records(whole.decode("utf-8") if whole else tail.decode("utf-8", errors="replace"))
    if not records or records[0][0] != list(CSV_COLUMNS):
        raise ScanOutputError(
            "The summary.csv in the output directory has different columns; "
            "use a new --out directory or move that file away."
        )
    body = records[1:] if whole else []
    if (body or (whole and tail)) and not resume:
        raise ScanOutputError(REFUSED_MESSAGE)
    keep = len(whole)
    if body and not (body[-1][2] and len(body[-1][0]) == len(CSV_COLUMNS)):
        body.pop()
        keep = (body[-1] if body else records[0])[1]
    if whole and keep < len(data):
        with open(summary, "rb+") as handle:
            handle.truncate(keep)
    elif not whole:
        with open(summary, "ab") as handle:
            handle.write(b"\n")
    urls = frozenset(url_identity(fields[1]) for fields, _, _ in body if len(fields) > 1)
    directories = frozenset(
        fields[_DIRECTORY_COLUMN] for fields, _, _ in body if len(fields) == len(CSV_COLUMNS)
    ) - {""}
    return Existing(urls, directories)


def summary_status_counts(out_dir: Path) -> Counter[str]:
    """How many rows of `summary.csv` have each status."""
    try:
        with open(out_dir / "summary.csv", encoding="utf-8", newline="") as handle:
            return Counter(row["status"] for row in csv.DictReader(handle))
    except (OSError, UnicodeDecodeError, csv.Error, KeyError):
        raise ScanOutputError(
            "Could not create or read the output directory; check the --out path."
        ) from None


def _free_directories(
    names: Sequence[str], entries: Sequence[Entry], existing: Existing
) -> list[str]:
    """`names` with every name that a row of an earlier run holds replaced for a new entry.

    Entries whose URL already has a row are not scanned and keep their name; the others get
    a name no row and no other entry uses, by a `_<n>` suffix.
    """
    taken = set(names) | existing.directories
    result = list(names)
    for position, (entry, name) in enumerate(zip(entries, names, strict=True)):
        if url_identity(entry.url) in existing.urls or name not in existing.directories:
            continue
        for number in range(1, len(taken) + 2):
            suffix = f"_{number}"
            candidate = name[: _MAX_DIRECTORY - len(suffix)] + suffix
            if candidate not in taken:
                break
        taken.add(candidate)
        result[position] = candidate
    return result


def _write_failure() -> ScanOutputError:
    return ScanOutputError("Could not write to the output directory; check the --out path.")


def _store(outcome: Outcome, directory: Path) -> None:
    if outcome.status != "ok":
        return
    try:
        directory.mkdir(parents=True, exist_ok=True)
        files = [("report.json", outcome.report_text)]
        if outcome.tools_list_text:
            files.append(("tools-list.json", outcome.tools_list_text))
        for name, text in files:
            with open(directory / name, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
    except OSError:
        raise _write_failure() from None


def _row(entry: Entry, outcome: Outcome, linted_at: str, directory: str) -> dict[str, str]:
    row = dict.fromkeys(CSV_COLUMNS, "")
    row.update(outcome.columns or {})
    row.update(
        server=cell(entry.name),
        url=cell(entry.url),
        status=outcome.status,
        linted_at=linted_at,
        directory=directory if outcome.status == "ok" else "",
        message=outcome.message,
    )
    return row


def _sync_directory(directory: Path) -> None:
    """Make a rename in `directory` durable where the platform lets a directory be synced."""
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


class _Summary:
    """The summary file open for appending during a run; every row is flushed as it is written.

    `size` is the number of bytes the file holds, so the offset where each row starts is known.
    """

    def __init__(self, out_dir: Path) -> None:
        self.path = out_dir / "summary.csv"
        self._handle = self._open()
        self.size = self.path.stat().st_size

    def _open(self):
        try:
            return open(self.path, "ab")
        except OSError:
            raise _write_failure() from None

    def append(self, row: Mapping[str, str]) -> int:
        """Write one row and return the offset where it starts."""
        line = io.StringIO(newline="")
        csv.writer(line, lineterminator="\n").writerow([row[c] for c in CSV_COLUMNS])
        data = line.getvalue().encode("utf-8")
        start = self.size
        try:
            self._handle.write(data)
            self._handle.flush()
        except OSError:
            raise _write_failure() from None
        self.size += len(data)
        return start

    def truncate(self, offset: int) -> None:
        """Keep the first `offset` bytes only, by writing a new file and replacing the old one."""
        self._handle.close()
        try:
            data = self.path.read_bytes()[:offset]
            descriptor, name = tempfile.mkstemp(dir=self.path.parent, prefix=".summary-")
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(name, self.path)
                _sync_directory(self.path.parent)
            except BaseException:
                Path(name).unlink(missing_ok=True)
                raise
        except OSError:
            raise _write_failure() from None
        self._handle = self._open()
        self.size = len(data)

    def close(self) -> None:
        self._handle.close()


def progress_line(done: int, total: int, counts: Mapping[str, int], elapsed_s: float) -> str:
    """`500 of 53444 done in this run: 280 ok, ...; 0:02:15 elapsed`, with whole seconds."""
    seconds = int(elapsed_s)
    clock = f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    tally = ", ".join(f"{counts.get(status, 0)} {status}" for status in STATUSES)
    return f"{done} of {total} done in this run: {tally}; {clock} elapsed"


_PROXY_VARIABLES = ("HTTPS_PROXY", "ALL_PROXY")


def _proxy_for_https(environ: Mapping[str, str]) -> bool:
    """Whether `environ` names a proxy the HTTP client would use for https.

    The variable names are read in any letter case, as the client reads them; system proxy
    settings and `NO_PROXY` are not consulted.
    """
    return any(value.strip() for name, value in environ.items() if name.upper() in _PROXY_VARIABLES)


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def scan_servers(
    entries: Sequence[Entry],
    out_dir: Path,
    *,
    environ: Mapping[str, str],
    timeout_s: float = TIMEOUT_S,
    max_retries: int = MAX_RETRIES,
    pause_s: float | None = None,
    save_tool_lists: bool = False,
    clock: Callable[[], datetime] = _utc_now,
    on_result: Callable[[Result], None] | None = None,
    resume: bool = False,
    lint_entry: Callable[[Entry], Awaitable[Outcome]] | None = None,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], Awaitable[None]] | None = None,
    domain_pause_s: float | None = None,
    check_connection: Callable[[], Awaitable[bool]] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> list[Result]:
    """Lint every entry, at most CONCURRENCY at a time, and write the results under `out_dir`.

    `environ` is where `header_env` names are looked up. `pause_s` defaults to `RETRY_PAUSE_S`,
    read when the scan starts. With `save_tool_lists`, each server that is `ok` also gets
    `tools-list.json` beside its report, in the shape `load_file` reads. A summary row is
    appended as each server finishes; the results come back in that order. Raises
    ScanOutputError when the output cannot be written. Nothing a server or a failure says is
    recorded.

    With `resume`, an entry whose URL already has a row in `summary.csv` is skipped and the
    results are those of this run only. Without it, a summary that holds a row is refused.

    A domain (see `domain_of`) has one connection at a time, and `domain_pause_s` (default
    `DOMAIN_PAUSE_S`) passes between the end of one and the start of the next. An entry that
    waits for its domain holds no slot: the entry earliest in the list whose domain is free
    starts when a slot is free. `lint_entry` replaces the step that contacts one server,
    `monotonic` and `sleep` the clock and the wait, which default to `time.monotonic` and
    `anyio.sleep`.

    After `OUTAGE_STREAK` results in a row whose server was never reached (error kinds in
    `CONNECTION_KINDS`), no entry is started until `check_connection` (default
    `connection_is_up`) has answered. The scan goes on, with the count started again, when the
    machine is online or `environ` names a proxy for https. When it is not, the entries in
    flight finish; if any reaches its server, the scan goes on and writes their rows. If none
    does, the rows of the streak are taken back out of `summary.csv`, the entries in flight get
    no row, and ConnectionDownError is raised. A server that answered always keeps its row.

    `on_progress` gets a `progress_line` every `PROGRESS_EVERY` results of this run and one at
    the end when the count is not a multiple of that.
    """
    pause = RETRY_PAUSE_S if pause_s is None else pause_s
    domain_pause = DOMAIN_PAUSE_S if domain_pause_s is None else domain_pause_s
    now = monotonic or time.monotonic
    is_up = check_connection or connection_is_up
    nap = sleep or anyio.sleep
    existing = prepare_output(out_dir, resume)
    directories = _free_directories(
        directory_names([entry.url for entry in entries]), entries, existing
    )
    pending = [
        (entry, directory)
        for entry, directory in zip(entries, directories, strict=True)
        if url_identity(entry.url) not in existing.urls
    ]
    read_one = lint_entry or partial(
        _lint_entry,
        environ=environ,
        timeout_s=timeout_s,
        max_retries=max_retries,
        pause_s=pause,
        save_tool_lists=save_tool_lists,
        sleep=nap,
    )
    results: list[Result] = []
    summary = _Summary(out_dir)
    streak: deque[int] = deque()
    tally: Counter[str] = Counter()
    started = now()

    def report_progress() -> None:
        if on_progress is not None:
            on_progress(progress_line(len(results), len(pending), tally, now() - started))

    # Each domain's entries in list order; `ready` holds the free domains by the list position
    # of their first entry, `waiting` the domains in their pause by the time it ends.
    queues: dict[str, deque[tuple[int, Entry, str]]] = {}
    for position, (entry, directory) in enumerate(pending):
        queues.setdefault(domain_of(entry.url), deque()).append((position, entry, directory))
    ready = [(queue[0][0], domain) for domain, queue in queues.items()]
    heapq.heapify(ready)
    waiting: list[tuple[float, int, str]] = []
    finished_in, finished_out = anyio.create_memory_object_stream[
        tuple[str, Entry, str, Outcome, float] | None
    ](math.inf)

    async def work(domain: str, entry: Entry, directory: str) -> None:
        outcome = await read_one(entry)
        finished_in.send_nowait((domain, entry, directory, outcome, now()))

    async def alarm(seconds: float, scope: anyio.CancelScope) -> None:
        with scope:
            await nap(seconds)
            finished_in.send_nowait(None)

    def record(entry: Entry, directory: str, outcome: Outcome) -> bool:
        """Write the row of a result; true when it completes a streak of connection failures."""
        linted_at = clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        _store(outcome, out_dir / directory)
        row = _row(entry, outcome, linted_at, directory)
        offset = summary.append(row)
        result = Result(entry, outcome.status, row)
        results.append(result)
        tally[outcome.status] += 1
        if on_result is not None:
            on_result(result)
        if len(results) % PROGRESS_EVERY == 0:
            report_progress()
        if outcome.kind not in CONNECTION_KINDS:
            streak.clear()
            return False
        streak.append(offset)
        return len(streak) == OUTAGE_STREAK

    state: dict[str, Any] = {"running": 0, "alarm": None, "alarm_at": 0.0}

    async def handle(message) -> None:
        domain, entry, directory, outcome, ended = message
        if queues[domain]:
            heapq.heappush(waiting, (ended + domain_pause, queues[domain][0][0], domain))
        else:
            del queues[domain]
        if record(entry, directory, outcome):
            await settle()

    async def settle() -> None:
        """Decide what a full streak means; no entry is started while this runs.

        The scan goes on when this machine's connection is up, when it is reached through a
        proxy (a direct connection says nothing about that path), or when an entry that was in
        flight reaches its server. Otherwise the streak's rows are taken back, the entries in
        flight get no row, and ConnectionDownError is raised.
        """
        if _proxy_for_https(environ) or await is_up():
            streak.clear()
            return
        held = []
        while state["running"]:
            message = await finished_out.receive()
            if message is None:
                state["alarm"], state["alarm_at"] = None, 0.0
            else:
                state["running"] -= 1
                held.append(message)
        if any(message[3].kind not in CONNECTION_KINDS for message in held):
            streak.clear()
            for message in held:
                await handle(message)
            return
        summary.truncate(streak[0])
        raise ConnectionDownError(len(results) - len(streak), len(streak))

    try:
        with finished_in, finished_out, contextlib.closing(summary):
            async with anyio.create_task_group() as group:
                while ready or waiting or state["running"]:
                    moment = now()
                    while waiting and waiting[0][0] <= moment:
                        _, position, domain = heapq.heappop(waiting)
                        heapq.heappush(ready, (position, domain))
                    while state["running"] < CONCURRENCY and ready:
                        _, domain = heapq.heappop(ready)
                        _, entry, directory = queues[domain].popleft()
                        state["running"] += 1
                        group.start_soon(work, domain, entry, directory)
                    if not state["running"]:
                        await nap(waiting[0][0] - moment)
                        continue
                    if (
                        state["running"] < CONCURRENCY
                        and waiting
                        and waiting[0][0] != state["alarm_at"]
                    ):
                        if state["alarm"] is not None:
                            state["alarm"].cancel()
                        state["alarm"], state["alarm_at"] = anyio.CancelScope(), waiting[0][0]
                        group.start_soon(alarm, waiting[0][0] - moment, state["alarm"])
                    message = await finished_out.receive()
                    if message is None:
                        state["alarm"], state["alarm_at"] = None, 0.0
                        continue
                    state["running"] -= 1
                    await handle(message)
                if state["alarm"] is not None:
                    state["alarm"].cancel()
                if len(results) % PROGRESS_EVERY:
                    report_progress()
    except BaseExceptionGroup as failure:
        for leaf in failure.exceptions:
            if isinstance(leaf, ScanOutputError | ConnectionDownError):
                raise leaf from None
        raise
    return results
