"""Lint many servers over streamable HTTP and keep a small record of each result.

The servers file names each server and, optionally, the environment variable that holds its
bearer token; it never holds a credential. Each server that answers gets its report and a
count of write indicators, and with `save_tool_lists` also the tool list as served; every
server gets one summary row. Nothing from a request is stored, and nothing is sent anywhere but
to the listed servers.
"""

import csv
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from os import PathLike
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import yaml

from vetlayer import __version__
from vetlayer.render import Report, build_report
from vetlayer.report_json import report_json
from vetlayer.rules import WriteFlag, finding_sort_key, r9, r11, run
from vetlayer.surface import Surface, SurfaceError, _check_url, read_url, surface_json

# Servers in flight at once, tries per server beyond the first (made only after a failure to
# connect, never after a timeout), the wait for one try, and the pause before a retry.
CONCURRENCY = 4
MAX_RETRIES = 1
TIMEOUT_S = 15.0
RETRY_PAUSE_S = 2.0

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
    "compressed": "compressed",
    "error": "error",
}
_HINT_KEYS = ("readOnlyHint", "destructiveHint")
UNSENDABLE_MESSAGE = (
    "The value of this entry's header_env variable cannot be sent as an HTTP header."
)
_SENDABLE = re.compile(r"[\x20-\x7e]+")

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ENTRY_KEYS = ("name", "url", "header_env")
_UNSAFE = re.compile(r"[^a-z0-9._-]")
_MAX_DIRECTORY = 100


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
    """What identifies a URL: scheme and host in lower case, the port unless it is the default."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port
    if port == {"http": 80, "https": 443}[scheme]:
        port = None
    return scheme, (parts.hostname or "").lower(), port, parts.path or "/"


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


@dataclass(frozen=True)
class Outcome:
    """What linting one server gave; the files and the row are made from it."""

    status: str
    message: str = ""
    report_text: str = ""
    indicators_text: str = ""
    tools_list_text: str = ""
    columns: Mapping[str, str] | None = None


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
    entry: Entry, environ: Mapping[str, str], timeout_s: float, max_retries: int, pause_s: float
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
        await anyio.sleep(pause_s)
    raise AssertionError("unreachable")  # pragma: no cover


def _lint_surface(surface: Surface) -> tuple[Report, list[WriteFlag]]:
    """The report and the write indicators of a surface."""
    report = build_report(surface, run(surface))
    flags = sorted(
        [*r9.RULE.flags(surface), *r11.RULE.flags(surface)],
        key=lambda flag: finding_sort_key(flag.finding),
    )
    return report, flags


def _has_hint(tool_annotations: object) -> bool:
    return isinstance(tool_annotations, dict) and any(
        isinstance(tool_annotations.get(key), bool) for key in _HINT_KEYS
    )


def _indicators(surface: Surface, report: Report, flags: Sequence[WriteFlag]) -> dict[str, object]:
    """The `write_indicators.json` document; a tool name comes from the report's own finding."""
    flagged = [found for found in report.findings if found.rule in ("R9", "R11")]
    if len(flagged) != len(flags):
        raise ValueError("write indicators and report findings disagree")
    findings = []
    for found, flag in zip(flagged, flags, strict=True):
        if found.rule != flag.finding.rule:
            raise ValueError("write indicators and report findings disagree")
        findings.append(
            {"rule": found.rule, "tool": found.tool, "where": flag.where, "word": flag.word}
        )
    return {
        "tools_with_hints": sum(_has_hint(tool.annotations) for tool in surface.tools),
        "findings": findings,
    }


def _word_counts(flags: Sequence[WriteFlag], rule: str) -> tuple[str, str]:
    """The number of annotation indicators and the other words as `word:count;...`."""
    ours = [flag for flag in flags if flag.finding.rule == rule]
    words = Counter(flag.word for flag in ours if flag.where != "annotations")
    annotations = sum(flag.where == "annotations" for flag in ours)
    return str(annotations), ";".join(f"{word}:{words[word]}" for word in sorted(words))


def _columns(report: Report, indicators: Mapping[str, object], flags: Sequence[WriteFlag]) -> dict:
    summary = report.summary
    r9_annotation, r9_words = _word_counts(flags, "R9")
    r11_annotation, r11_words = _word_counts(flags, "R11")
    return {
        "tools": str(summary.tools),
        "critical": str(summary.critical),
        "warning": str(summary.warning),
        "info": str(summary.info),
        "worst_rule": report.findings[0].rule if report.findings else "",
        "tools_with_hints": str(indicators["tools_with_hints"]),
        "r9_annotation": r9_annotation,
        "r9_words": r9_words,
        "r11_annotation": r11_annotation,
        "r11_words": r11_words,
    }


def _ok(surface: Surface, served: str, save_tool_lists: bool) -> Outcome:
    """The outcome of a surface that was read. `served` is `surface_json(surface)`."""
    report, flags = _lint_surface(surface)
    indicators = _indicators(surface, report, flags)
    return Outcome(
        "ok",
        report_text=report_json(report),
        indicators_text=json.dumps(indicators, indent=2, ensure_ascii=True) + "\n",
        tools_list_text=served if save_tool_lists else "",
        columns=_columns(report, indicators, flags),
    )


def _holds_key(key: str, *texts: str) -> bool:
    """Whether `key` occurs in any of `texts`, as sent or as JSON writes it inside a string.

    The two forms differ when the key holds `"` or `\\`. The match is exact and
    case-sensitive. An empty key matches nothing.
    """
    if not key:
        return False
    forms = {key, json.dumps(key)[1:-1]}
    return any(form in text for form in forms for text in texts)


def _repeats_key(outcome: Outcome, served: str, key: str) -> bool:
    """Whether `key` occurs in what the server served or in any text that would be written.

    `served` is the surface as `surface_json` writes it, so it holds every name, title,
    description, schema and annotation the server sent; the texts to be written, the row's
    message among them, are searched too, because a finding quotes the surface in its own
    words. The match covers the whole value: a copy that is encoded, split or altered is not
    caught. A very short key matches almost any server, which is then refused rather than
    written.
    """
    return _holds_key(
        key,
        served,
        outcome.message,
        outcome.report_text,
        outcome.indicators_text,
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
) -> Outcome:
    """Lint one server. A failure of any kind becomes an outcome with a fixed message.

    No outcome carries the key the entry sent, in its message or anywhere else: one that does
    is replaced by `ECHOED_KEY_MESSAGE`.
    """
    key = _key_of(entry, environ)
    served = ""
    try:
        surface = await _read(entry, environ, timeout_s, max_retries, pause_s)
        served = surface_json(surface) if save_tool_lists or key else ""
        outcome = _ok(surface, served, save_tool_lists)
    except SurfaceError as exc:
        if exc.kind == "auth":
            sent = any(name == "Authorization" for name, _ in _headers(entry, environ))
            outcome = Outcome(
                "auth_required", message=AUTH_MESSAGE_KEY_REFUSED if sent else AUTH_MESSAGE_NO_KEY
            )
        else:
            outcome = Outcome(_STATUS_OF_KIND[exc.kind], message=str(exc))
    except Exception:
        # The exception text is dropped: it can quote the server or the request.
        outcome = Outcome("error", message=UNEXPECTED_MESSAGE)
    if _repeats_key(outcome, served, key):
        return Outcome("error", message=ECHOED_KEY_MESSAGE)
    return outcome


# --- the output ---------------------------------------------------------------------------------


def cell(text: str) -> str:
    """Text for a spreadsheet cell: one clean line, and no formula start.

    Control, format and line or paragraph separator characters become spaces, runs of
    whitespace collapse to one space and both ends are stripped; only then does a leading
    `=`, `+`, `-` or `@` get a `'` in front.
    """
    spaced = "".join(
        " " if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char for char in text
    )
    clean = " ".join(spaced.split())
    return "'" + clean if clean[:1] in ("=", "+", "-", "@") else clean


def prepare_output(out_dir: Path) -> None:
    """Make the output directory and the summary file; refuse a summary with another header."""
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        summary = out_dir / "summary.csv"
        if summary.exists() and summary.stat().st_size > 0:
            with open(summary, encoding="utf-8", newline="") as handle:
                header = next(csv.reader(handle), [])
            if header != list(CSV_COLUMNS):
                raise ScanOutputError(
                    "The summary.csv in the output directory has different columns; "
                    "use a new --out directory or move that file away."
                )
            _end_with_newline(summary)
            return
        with open(summary, "w", encoding="utf-8", newline="") as handle:
            csv.writer(handle, lineterminator="\n").writerow(CSV_COLUMNS)
    except (OSError, UnicodeDecodeError, csv.Error):
        raise ScanOutputError(
            "Could not create or read the output directory; check the --out path."
        ) from None


def _end_with_newline(path: Path) -> None:
    """Make the file end a line, so an appended row never joins the last one."""
    with open(path, "rb+") as handle:
        handle.seek(-1, 2)
        if handle.read(1) != b"\n":
            handle.write(b"\n")


def _write_failure() -> ScanOutputError:
    return ScanOutputError("Could not write to the output directory; check the --out path.")


def _store(outcome: Outcome, directory: Path) -> None:
    if outcome.status != "ok":
        return
    try:
        directory.mkdir(parents=True, exist_ok=True)
        files = [
            ("report.json", outcome.report_text),
            ("write_indicators.json", outcome.indicators_text),
        ]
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


def _append(out_dir: Path, row: Mapping[str, str]) -> None:
    try:
        with open(out_dir / "summary.csv", "a", encoding="utf-8", newline="") as handle:
            csv.writer(handle, lineterminator="\n").writerow([row[c] for c in CSV_COLUMNS])
            handle.flush()
    except OSError:
        raise _write_failure() from None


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
) -> list[Result]:
    """Lint every entry, at most CONCURRENCY at a time, and write the results under `out_dir`.

    `environ` is where `header_env` names are looked up. `pause_s` defaults to `RETRY_PAUSE_S`,
    read when the scan starts. With `save_tool_lists`, each server that is `ok` also gets
    `tools-list.json` beside its report, in the shape `load_file` reads. A summary row is
    appended as each server finishes; the results come back in that order. Raises
    ScanOutputError when the output cannot be written. Nothing a server or a failure says is
    recorded.
    """
    pause = RETRY_PAUSE_S if pause_s is None else pause_s
    prepare_output(out_dir)
    directories = directory_names([entry.url for entry in entries])
    limiter = anyio.CapacityLimiter(CONCURRENCY)
    writer = anyio.Lock()
    results: list[Result] = []

    async def work(entry: Entry, directory: str) -> None:
        async with limiter:
            outcome = await _lint_entry(
                entry, environ, timeout_s, max_retries, pause, save_tool_lists
            )
        linted_at = clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        async with writer:
            _store(outcome, out_dir / directory)
            row = _row(entry, outcome, linted_at, directory)
            _append(out_dir, row)
            result = Result(entry, outcome.status, row)
            results.append(result)
            if on_result is not None:
                on_result(result)

    try:
        async with anyio.create_task_group() as group:
            for entry, directory in zip(entries, directories, strict=True):
                group.start_soon(work, entry, directory)
    except BaseExceptionGroup as failure:
        for leaf in failure.exceptions:
            if isinstance(leaf, ScanOutputError):
                raise leaf from None
        raise
    return results
