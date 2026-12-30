"""Command line entry point."""

import json
import math
import os
import re
import sys
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import anyio
import typer

from vetlayer import __version__
from vetlayer.config import ConfigError, load_config
from vetlayer.echo import header_pieces, repeats
from vetlayer.guard import cannot_be_shown
from vetlayer.index import OVER_CAP, ReindexError
from vetlayer.index import reindex as rebuild_index
from vetlayer.playbook import (
    Counted,
    PlaybookError,
    check,
    count_followed,
    load_playbook,
    standing_text,
)
from vetlayer.proxy import http as proxy_http
from vetlayer.proxy import stdio as proxy_stdio
from vetlayer.recorded import SENTENCES, RecordingRun, run_recording_rules
from vetlayer.render import MESSAGE_LIMIT, RecordingsNote, build_report, to_html, to_markdown
from vetlayer.report import (
    NoSessionError,
    ReportError,
    files_left_out_line,
    left_out_line,
    make_report,
    over_cap_line,
    render_json,
    render_text,
)
from vetlayer.report_json import report_json
from vetlayer.rules import (
    NOT_RUN,
    RULE_TOTAL,
    RULES,
    SEVERITY_ORDER,
    Finding,
    NotRun,
    exit_code,
    r12,
    r14,
    rule_number,
    run,
    sort_findings,
)
from vetlayer.scan import (
    STATUSES,
    TIMEOUT_S,
    ConnectionDownError,
    Result,
    ScanFileError,
    ScanOutputError,
    load_servers,
    scan_servers,
    summary_status_counts,
)
from vetlayer.surface import (
    Surface,
    SurfaceError,
    load_file,
    load_stdio,
    load_url,
    one_line,
    parse_command,
    parse_header,
    split_command,
    surface_json,
)

app = typer.Typer(
    name="vetlayer",
    help="The vetting layer for MCP servers.",
    no_args_is_help=True,
    add_completion=False,
    # Rich's pretty exceptions print locals and the chained cause; neither may reach the
    # user, because a command's first word can carry a credential.
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"vetlayer {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_print_version,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """The vetting layer for MCP servers."""


class FailOn(StrEnum):
    """Severities that can turn the exit code to 1; `info` never can."""

    critical = "critical"
    warning = "warning"


ECHOED_HEADER_MESSAGE = (
    "vetlayer: the server's reply repeats a value given with --header; nothing was printed "
    "or written. A very short value in a header that is always checked matches almost any reply."
)


def _repeats_header(headers: list[tuple[str, str]], *texts: str) -> bool:
    """Whether any of `texts` repeats a header value, by the rule for its name (`vetlayer.echo`)."""
    return any(
        repeats(piece, *texts) for name, value in headers for piece in header_pieces(name, value)
    )


def _positive(value: float) -> float:
    """A `--timeout`: greater than zero and finite, so that no server can be waited on forever."""
    if not value > 0:
        raise typer.BadParameter("must be greater than zero.")
    if not math.isfinite(value):
        raise typer.BadParameter("must be a finite number.")
    return value


class Format(StrEnum):
    """Report formats for `lint --format`."""

    text = "text"
    json = "json"
    markdown = "markdown"
    html = "html"


RECORDINGS_NAME = "recordings"
# What each rule not run needs. A rule of the tool list needs one; R8, R12 and R14 need a
# recording they could read; the rest are those of `NOT_RUN`.
NEEDS_TOOL_LIST = "a tool list"
NEEDS_RECORDED = {
    "R8": "a recorded error message with a word count",
    "R12": "a recorded session",
    "R14": "a recorded answer with a size",
}
# What R14 needs when the guard held or refused calls: the answers to those are the proxy's own.
NEEDS_PASSED_ON = "an answer with a size to a tool call that was passed on to the server"


def _positive_count(value: int | None) -> int | None:
    """A `--max-calls` or `--max-result-bytes`: a whole number greater than zero."""
    if value is not None and value < 1:
        raise typer.BadParameter("must be greater than zero.")
    return value


def _recording_directory(
    from_recording: list[str] | None, max_calls: int | None, max_result_bytes: int | None
) -> Path | None:
    """The directory of `--from-recording`, None when it is not given. Refuses the option twice
    and a limit without it."""
    if from_recording and len(from_recording) > 1:
        raise typer.BadParameter(SENTENCES["twice"])
    if not from_recording:
        if max_calls is not None or max_result_bytes is not None:
            raise typer.BadParameter(SENTENCES["limits_alone"])
        return None
    if not from_recording[0]:
        raise typer.BadParameter(SENTENCES["empty"])
    return Path(from_recording[0])


def _say_files_of_no_session(exc: ReportError) -> None:
    """For a refusal of a directory with no recorded session, the lines on stderr that come
    before its sentence: the files past the cap, then the files the index left out."""
    if not isinstance(exc, NoSessionError):
        return
    if exc.files > exc.files_read:
        typer.echo(over_cap_line(exc.files, exc.files_read), err=True)
    if exc.files_read:
        typer.echo(files_left_out_line(exc.files_read, exc.files_read), err=True)


def _read_recording(directory: Path, max_calls: int, max_result_bytes: int) -> RecordingRun:
    """R8, R12 and R14 over the recordings; a directory or index that cannot be used, or
    a directory with no recorded session, prints its fixed sentence and exits 2."""
    try:
        result = run_recording_rules(directory, max_calls, max_result_bytes)
    except ReportError as exc:
        _say_files_of_no_session(exc)
        typer.echo(f"vetlayer: {exc}", err=True)
        raise typer.Exit(2) from None
    if result.files > result.files_read:
        typer.echo(over_cap_line(result.files, result.files_read), err=True)
    if result.files_left_out:
        typer.echo(files_left_out_line(result.files_left_out, result.files_read), err=True)
    if result.skipped:
        typer.echo(left_out_line(result.skipped), err=True)
    return result


def _recordings_note(
    recorded: RecordingRun, tool_list: bool, max_calls: int, max_result_bytes: int
) -> RecordingsNote:
    """What the run did: the rules that ran, in rule order, and the fixed sentences."""
    ran = set(recorded.ran) | ({rule.id for rule in RULES} if tool_list else set())
    notes = list(recorded.notes)
    if not tool_list:
        notes.insert(0, SENTENCES["needs_tool_list"])
    return RecordingsNote(
        tool_list_read=tool_list,
        rules_run=sorted(ran, key=rule_number),
        max_calls=max_calls,
        max_result_bytes=max_result_bytes,
        notes=notes,
    )


def _not_run_rules(recordings: RecordingsNote) -> tuple[NotRun, ...]:
    """Every rule of the fourteen that did not run, in rule order, with what it needs."""
    needs = dict(NEEDS_RECORDED)
    if r14.NO_ANSWERS_PASSED_ON in recordings.notes:
        needs["R14"] = NEEDS_PASSED_ON
    known = {rule.id: NotRun(rule.id, rule.title, NEEDS_TOOL_LIST) for rule in RULES}
    for rule in NOT_RUN:
        known[rule.id] = NotRun(rule.id, rule.title, needs.get(rule.id, rule.needs))
    return tuple(
        known[key] for key in sorted(known, key=rule_number) if key not in recordings.rules_run
    )


def _finding_line(found: Finding) -> str:
    """One indented line of a group; server-supplied text is cut to its first printable line."""
    tool = one_line(found.tool) if found.tool else ""
    message = one_line(found.message, MESSAGE_LIMIT)
    return "  " + "  ".join([found.severity, tool or "-", message])


def _tally(findings: list[Finding]) -> str:
    """The counts by severity, critical first, leaving out a severity with none."""
    counts = Counter(found.severity for found in findings)
    return ", ".join(f"{counts[sev]} {sev}" for sev in SEVERITY_ORDER if counts[sev])


def _group_header(rule_id: str, group: list[Finding]) -> str:
    """The rule id, its title (none for an id the registry lacks) and the counts by severity."""
    titles = {rule.id: rule.title for rule in (*RULES, *NOT_RUN)}
    tally = _tally(group)
    return "  ".join(part for part in (rule_id, titles.get(rule_id), f"({tally})") if part)


EXIT_REASONS = {
    ("critical", 1): "at least one finding is critical",
    ("critical", 0): "no finding is critical",
    ("warning", 1): "at least one finding is critical or a warning (--fail-on warning)",
    ("warning", 0): "no finding is critical or a warning (--fail-on warning)",
}


def _summary_line(
    findings: list[Finding], fail_on: str, verbose: bool, ran_count: int = len(RULES)
) -> str:
    if findings:
        noun = "finding" if len(findings) == 1 else "findings"
        head = f"{len(findings)} {noun}: {_tally(findings)}."
    else:
        head = "No findings."
    code = exit_code(findings, fail_on)
    ran = f"{ran_count} of the {RULE_TOTAL} rules ran"
    ran += "." if verbose else " (--verbose lists the rest)."
    return f"{head} {ran} Exit code {code}: {EXIT_REASONS[(fail_on, code)]}."


def _not_run_block(
    not_run: tuple[NotRun, ...] = NOT_RUN, said: str = "need more than a tool list"
) -> list[str]:
    """The lines that name the rules this run does not apply, then a blank line."""
    lines = [f"Not run: {len(not_run)} of the {RULE_TOTAL} rules {said}."]
    lines.extend(f"  {rule.id}  {rule.title}: needs {rule.needs}" for rule in not_run)
    return [*lines, ""]


def text_report(
    surface: Surface,
    findings: list[Finding],
    fail_on: str = "critical",
    verbose: bool = False,
    recordings: RecordingsNote | None = None,
) -> str:
    """The text format: the tool count, one group per rule with findings (in rule order), with
    `verbose` the rules not run, and a closing summary line. Ends in a newline.

    A run that read recordings passes `recordings`: the head says when no tool list was read, its
    fixed sentences follow the groups, and the rules it ran are counted in the summary and the
    rules it did not run are the ones `verbose` lists."""
    count = len(surface.tools)
    noun = "tool" if count == 1 else "tools"
    name = one_line(surface.server_name or "") or "server"
    groups: dict[str, list[Finding]] = {}
    for found in findings:
        groups.setdefault(found.rule, []).append(found)

    listed = (
        f"{count} {noun}"
        if recordings is None or recordings.tool_list_read
        else SENTENCES["no_list"]
    )
    lines = [f"{name}: {listed}", ""]
    for rule_id in sorted(groups, key=rule_number):
        lines.append(_group_header(rule_id, groups[rule_id]))
        lines.extend(_finding_line(found) for found in groups[rule_id])
        lines.append("")
    if recordings is not None and recordings.notes:
        lines.extend([*recordings.notes, ""])
    if verbose:
        if recordings is None:
            lines.extend(_not_run_block())
        else:
            lines.extend(_not_run_block(_not_run_rules(recordings), "did not run"))
    ran = len(RULES) if recordings is None else len(recordings.rules_run)
    lines.append(_summary_line(findings, fail_on, verbose, ran))
    return "\n".join(lines) + "\n"


def _check_sources(
    stdio: list[str] | None,
    file: list[str] | None,
    url: list[str] | None,
    header: list[str] | None,
    recorded: bool = False,
) -> None:
    """Refuse a tool-list source that is not exactly one of --stdio, --file and --url, and a
    --header without --url. A run that reads recordings may give no source."""
    for name, values in (("--stdio", stdio), ("--file", file), ("--url", url)):
        if values and len(values) > 1:
            raise typer.BadParameter(f"{name} was given more than once; give it once.")
    given = sum(bool(values) for values in (stdio, file, url))
    if given != 1 and not (recorded and given == 0):
        raise typer.BadParameter("give exactly one of --file, --stdio and --url.")
    if header and not url:
        raise typer.BadParameter("--header is valid only with --url.")


def _load_surface(
    stdio: list[str] | None,
    file: list[str] | None,
    url: list[str] | None,
    header: list[str] | None,
    timeout: float,
) -> tuple[Surface, list[tuple[str, str]]]:
    """The tool list of the one source given, with the parsed headers. A server or file that
    cannot be read prints its message (or the header notice) and exits 2."""
    headers: list[tuple[str, str]] = []
    try:
        if stdio:
            surface = load_stdio(stdio[0], timeout_s=timeout)
        elif file:
            surface = load_file(file[0])
        else:
            assert url
            headers = [parse_header(text) for text in header or []]
            surface = load_url(url[0], headers=headers, timeout_s=timeout)
    except SurfaceError as exc:
        # Only the message is printed: the chained cause may hold text it leaves out.
        shown = ECHOED_HEADER_MESSAGE if _repeats_header(headers, str(exc)) else f"vetlayer: {exc}"
        typer.echo(shown, err=True)
        raise typer.Exit(2) from None
    return surface, headers


# Click's own messages for extra arguments and unknown options quote them, and they can be the tail
# of a header or a server command the person forgot to quote. The command takes both in and
# refuses with fixed text.
@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def lint(
    ctx: typer.Context,
    stdio: Annotated[
        list[str] | None,
        typer.Option(
            "--stdio",
            metavar="COMMAND",
            help="Command that starts the MCP server over stdio.",
        ),
    ] = None,
    file: Annotated[
        list[str] | None,
        typer.Option(
            "--file",
            metavar="PATH",
            help="Saved tools/list JSON file to read instead of starting a server.",
        ),
    ] = None,
    url: Annotated[
        list[str] | None,
        typer.Option(
            "--url",
            metavar="URL",
            help="Streamable HTTP endpoint of the MCP server (http:// or https://).",
        ),
    ] = None,
    header: Annotated[
        list[str] | None,
        typer.Option(
            "--header",
            metavar="'NAME: VALUE'",
            help=(
                "HTTP header sent on every request to --url; repeat for more. "
                "Quote it. --header is valid only with --url."
            ),
        ),
    ] = None,
    timeout: float = typer.Option(
        30.0,
        "--timeout",
        callback=_positive,
        help="Seconds to wait for the server before giving up (--stdio and --url).",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Alias for --format json; it goes away after one release.",
    ),
    output_format: Annotated[
        Format | None,
        typer.Option(
            "--format",
            case_sensitive=True,
            show_default=False,
            help="Report format: text (the default), json, markdown or html.",
        ),
    ] = None,
    output: str | None = typer.Option(
        None,
        "--output",
        help="Write the report to this file instead of printing it; the exit code is the same.",
    ),
    fail_on: Annotated[
        FailOn,
        typer.Option(
            "--fail-on",
            case_sensitive=True,
            help="Lowest severity that makes the exit code 1.",
        ),
    ] = FailOn.critical,
    verbose: bool = typer.Option(
        False,
        "--verbose",
        help="Text format only: also list the rules that were not run and what each needs.",
    ),
    from_recording: Annotated[
        list[str] | None, typer.Option("--from-recording", metavar="DIR", hidden=True)
    ] = None,
    max_calls: Annotated[
        int | None, typer.Option("--max-calls", callback=_positive_count, hidden=True)
    ] = None,
    max_result_bytes: Annotated[
        int | None, typer.Option("--max-result-bytes", callback=_positive_count, hidden=True)
    ] = None,
) -> None:
    """Grade a server's tool definitions against the design rules.

    Give exactly one source: --file (a saved tools/list JSON file), --stdio (a
    command that starts a server) or --url (a streamable HTTP endpoint, with
    --header for any credentials it needs).

    Prints the tool count, the findings grouped by rule in rule order, and a closing
    line with the totals and the exit code. With --verbose (text format only), it also names the
    rules that were not run and what each needs. Exits 1 when a finding is
    critical (with --fail-on warning, also a warning), 2 when the server or file
    cannot be read, otherwise 0. With --url, if the server's reply repeats a --header value,
    nothing is printed or written and the exit code is 2. A header named Authorization,
    Proxy-Authorization or Cookie, or with key, token, secret, auth or password in its name,
    is always checked; any other header is checked when its value has 12 characters or more.
    """
    if ctx.args:
        raise typer.BadParameter(
            "unexpected extra arguments or an unknown option; check the option names, "
            "and if a --header or --stdio value has spaces, put it in quotes."
        )
    recording = _recording_directory(from_recording, max_calls, max_result_bytes)
    _check_sources(stdio, file, url, header, recorded=recording is not None)
    if as_json and output_format not in (None, Format.json):
        raise typer.BadParameter("--json means --format json; give only one of them.")
    shown_format = output_format or (Format.json if as_json else Format.text)
    if verbose and shown_format is not Format.text:
        raise typer.BadParameter("--verbose applies to the text format only.")
    recorded = None
    calls_limit = r12.DEFAULT_LIMIT if max_calls is None else max_calls
    bytes_limit = r14.DEFAULT_LIMIT if max_result_bytes is None else max_result_bytes
    if recording is not None:
        recorded = _read_recording(recording, calls_limit, bytes_limit)
    if stdio or file or url:
        surface, headers = _load_surface(stdio, file, url, header, timeout)
        findings = run(surface)
    else:
        surface, headers, findings = Surface(server_name=RECORDINGS_NAME, tools=[]), [], []
    note = None
    if recorded is not None:
        findings = sort_findings([*findings, *recorded.findings])
        note = _recordings_note(recorded, bool(stdio or file or url), calls_limit, bytes_limit)
    report = _report(shown_format, surface, findings, fail_on.value, verbose, note)
    if _repeats_header(headers, surface_json(surface), report):
        typer.echo(ECHOED_HEADER_MESSAGE, err=True)
        raise typer.Exit(2)
    if output is None:
        typer.echo(report, nl=False)
    else:
        try:
            with open(output, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(report)
        except (OSError, ValueError):
            # The path and the error text are not echoed: neither is ours to repeat.
            typer.echo(
                "vetlayer: could not write the report to the --output path; "
                "check that its directory exists and is writable.",
                err=True,
            )
            raise typer.Exit(2) from None
    raise typer.Exit(exit_code(findings, fail_on.value))


def _report(
    fmt: Format,
    surface: Surface,
    findings: list[Finding],
    fail_on: str = "critical",
    verbose: bool = False,
    recordings: RecordingsNote | None = None,
) -> str:
    """The whole report in one format, ending in a newline."""
    if fmt is not Format.text:
        report = build_report(surface, findings, recordings)
        if fmt is Format.markdown:
            return to_markdown(report)
        if fmt is Format.html:
            return to_html(report)
        return report_json(report)
    return text_report(surface, findings, fail_on, verbose, recordings)


def _result_line(result: Result) -> str:
    line = f"{result.status}  {one_line(result.entry.name) or '-'}"
    if result.status == "ok":
        row = result.row
        counts = f"{row['tools']} tools, {row['critical']} critical, {row['warning']} warning"
        line += f"  {counts}, {row['info']} info"
    return line


# Like `lint`, the command takes extra arguments and unknown options in and refuses them with
# fixed text, because Click's own message would quote them.
@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def scan(
    ctx: typer.Context,
    servers: Annotated[
        str,
        typer.Option(
            "--servers",
            metavar="PATH",
            help="YAML file listing the servers: name, url and optionally header_env.",
        ),
    ],
    out: Annotated[
        str,
        typer.Option("--out", metavar="DIR", help="Directory for the reports and summary.csv."),
    ],
    save_tool_lists: Annotated[
        bool,
        typer.Option(
            "--save-tool-lists",
            help="Also save each tool list as served to <DIR>/<host>/tools-list.json.",
        ),
    ] = False,
    resume: Annotated[
        bool,
        typer.Option(
            "--resume",
            help=(
                "Go on from the summary.csv in DIR: a server that already has a row is not "
                "contacted again. Without it, a DIR that already holds results is refused; "
                "use a new --out directory or add --resume. An empty or missing DIR is a "
                "normal first run."
            ),
        ),
    ] = False,
    timeout: float = typer.Option(
        TIMEOUT_S,
        "--timeout",
        callback=_positive,
        help="Seconds to wait for each server before giving up.",
    ),
) -> None:
    """Lint every server of a YAML file over streamable HTTP and keep a summary.

    Writes <DIR>/<host>/report.json for each server that answers, and one row per server
    to <DIR>/summary.csv. With --save-tool-lists each such server also gets
    <DIR>/<host>/tools-list.json, its tool list as served, in the shape `lint --file` reads;
    nothing from the request is written. `header_env` names an environment variable whose
    value is sent as a bearer token to that server only.

    A scan makes one connection at a time to a domain (the last two labels of the host) and
    waits a second between two of them. It prints one line per server on stdout and, on stderr,
    a progress line every 500 results. After 20 results in a row that never reached their
    server, it checks this machine's own connection (not behind a proxy). If that is down and no
    entry in flight reaches its server, it stops, takes those 20 rows back out of the summary
    and exits 3; those entries have no row, and the same command with --resume scans them. A
    server that answered is never contacted again.

    Exits 0 when the scan ran to the end, whatever the servers answered, 2 when the file or
    the output directory cannot be used, and 3 when the connection of this machine is down.
    """
    if ctx.args:
        raise typer.BadParameter("unexpected extra arguments or an unknown option.")
    try:
        entries = load_servers(servers)
        results = anyio.run(
            lambda: scan_servers(
                entries,
                Path(out),
                environ=os.environ,
                timeout_s=timeout,
                save_tool_lists=save_tool_lists,
                resume=resume,
                on_result=lambda result: typer.echo(_result_line(result)),
                on_progress=lambda line: typer.echo(line, err=True),
            )
        )
        counts = summary_status_counts(Path(out))
    except (ScanFileError, ScanOutputError) as exc:
        typer.echo(f"vetlayer: {exc}", err=True)
        raise typer.Exit(2) from None
    except ConnectionDownError as down:
        typer.echo(
            "vetlayer: the connection of this machine looks down: "
            f"stopped after {down.added} results; the last {down.taken_back} were taken back. "
            "Run the same command with --resume.",
            err=True,
        )
        raise typer.Exit(3) from None
    tally = ", ".join(f"{counts[status]} {status}" for status in STATUSES)
    typer.echo(f"{counts.total()} servers: {tally} ({len(results)} in this run)")


def _refuse(key: str, sentences: Mapping[str, str] = proxy_stdio.DIAGNOSTICS) -> typer.Exit:
    return _refuse_with(sentences[key])


def _refuse_with(sentence: str) -> typer.Exit:
    """The exit code is 2 also when nobody can read stderr."""
    proxy_stdio.say(sentence)
    return typer.Exit(2)


REQUIRE_GUARD = "--require-guard"
# White space other than a space and a tab, such as a line end or a no-break space.
_OTHER_SPACE = re.compile(r"[^\S \t]+")


def _swallowed(words: list[str]) -> bool:
    """True when `--require-guard`, alone or with `=` and a value, is one of the `words` of the
    value of another option, where it would require nothing. What counts as a word is in
    "Requiring the guard" in `vetlayer.config`."""
    read = words + [part for word in words for part in _OTHER_SPACE.split(word)]
    shown = ("".join(char for char in word if not cannot_be_shown(char)) for word in read)
    return any(word.strip().partition("=")[0] == REQUIRE_GUARD for word in shown)


def _command_words(command: str) -> list[str]:
    """The words of a `--stdio` command; none for one that cannot be split, which
    `parse_command` refuses."""
    try:
        return split_command(command)
    except SurfaceError:
        return []


def _open(descriptor: int) -> bool:
    try:
        os.fstat(descriptor)
    except OSError:
        return False
    return True


def _over_http(
    upstream_url: list[str],
    listen: list[str],
    rewrite_host: bool,
    allow_origin: list[str],
    allow_host: list[str],
    max_body_mb: list[str],
    where: Path,
    require_guard: bool,
    allow_anonymous: bool,
) -> typer.Exit:
    """The HTTP form of `proxy`, after its usage is checked; a config that asks for a guard, or
    `--require-guard`, never gets a relay without one."""
    try:
        config = load_config(where, require_guard=require_guard)
    except ConfigError as exc:
        return _refuse_with(str(exc))
    try:
        if config.guard is not None and config.guard.max_calls is not None:
            raise proxy_http.StartRefused("max_calls")
        settings = proxy_http.read_settings(
            upstream_url[0],
            listen[0],
            rewrite_host=rewrite_host,
            allow_origin=allow_origin,
            allow_host=allow_host,
            **({"max_body_mb": max_body_mb[0]} if max_body_mb else {}),
        )
        code = proxy_http.relay_http(
            settings,
            where,
            allowlist=config.allowlist,
            max_file_bytes=config.max_file_bytes,
            max_total_bytes=config.max_total_bytes,
            guard=config.guard,
            allow_anonymous=allow_anonymous,
            require_recording=config.require_recording,
        )
        return typer.Exit(code)
    except proxy_http.StartRefused as exc:
        return _refuse(exc.key, proxy_http.DIAGNOSTICS)


def _streams_open() -> bool:
    """True when stdin and stdout were open when the interpreter started and still are. The
    interpreter sets `sys.__stdin__` or `sys.__stdout__` to None for a descriptor that was closed
    then, and a file opened later, as by an import, can have taken its number since."""
    return sys.__stdin__ is not None and sys.__stdout__ is not None and _open(0) and _open(1)


@app.command(
    hidden=True, context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def proxy(
    ctx: typer.Context,
    stdio: Annotated[
        list[str] | None,
        typer.Option(
            "--stdio",
            metavar="COMMAND",
            help=(
                "The command that starts the MCP server; split shell-style, no shell runs. "
                "The only place the upstream command comes from."
            ),
        ),
    ] = None,
    directory: Annotated[
        list[str] | None,
        typer.Option(
            "--dir",
            metavar="PATH",
            help="Where sessions are recorded; PATH/config.toml sets what is kept and the cap.",
        ),
    ] = None,
    # Hidden, so the help does not name it. It has no negative form, and giving it twice is
    # giving it once.
    require_guard: Annotated[
        bool,
        typer.Option(
            REQUIRE_GUARD,
            hidden=True,
            help="Refuse to start unless PATH/config.toml lists a guarded tool.",
        ),
    ] = False,
    # The HTTP form, hidden too. Each value is read as text, so that a refusal of click, which
    # repeats the value, is never printed.
    upstream_url: Annotated[
        list[str] | None,
        typer.Option("--upstream-url", metavar="URL", hidden=True, help="The MCP server's URL."),
    ] = None,
    listen: Annotated[
        list[str] | None,
        typer.Option("--listen", metavar="IP:PORT", hidden=True, help="Where to listen."),
    ] = None,
    rewrite_host: Annotated[
        bool,
        typer.Option("--rewrite-host", hidden=True, help="Send the host of URL as Host."),
    ] = False,
    allow_origin: Annotated[
        list[str] | None,
        typer.Option(
            "--allow-origin",
            metavar="ORIGIN",
            hidden=True,
            help="An origin a request may name besides this machine's own.",
        ),
    ] = None,
    allow_host: Annotated[
        list[str] | None,
        typer.Option(
            "--allow-host",
            metavar="NAME",
            hidden=True,
            help="A name that Host may have besides this machine's own.",
        ),
    ] = None,
    max_body_mb: Annotated[
        list[str] | None,
        typer.Option(
            "--max-body-mb", metavar="N", hidden=True, help="The cap on a request's body."
        ),
    ] = None,
    allow_anonymous: Annotated[
        bool,
        typer.Option(
            "--allow-anonymous",
            hidden=True,
            help="Count all callers without a credential or a session as one, for the guard.",
        ),
    ] = False,
) -> None:
    """Relay an MCP stdio session between the client and COMMAND, recording it."""
    # No refusal below repeats a word of the command line: any word may carry a credential,
    # and a client logs what the proxy prints on stderr.
    try:
        if os.name != "posix":
            raise _refuse("not_posix")
        over_http = bool(
            upstream_url
            or listen
            or rewrite_host
            or allow_origin
            or allow_host
            or max_body_mb
            or allow_anonymous
        )
        if over_http and (
            stdio
            or len(upstream_url or []) != 1
            or len(listen or []) != 1
            or len(max_body_mb or []) > 1
            or len(directory or []) > 1
            or ctx.args
            or directory == [""]
        ):
            raise _refuse("usage", proxy_http.DIAGNOSTICS)
        if len(stdio or []) > 1 or len(directory or []) > 1 or ctx.args or directory == [""]:
            raise _refuse("usage")
        # `--dir $DIR --require-guard` with DIR unset gives the option to `--dir`.
        if directory and _swallowed(re.split(r"[ \t]+", directory[0])):
            raise _refuse("require_guard_in_dir")
        # `--stdio "server --require-guard"` gives the option to the server.
        if stdio and _swallowed(_command_words(stdio[0])):
            raise _refuse("require_guard_in_stdio")
        where = Path(directory[0]) if directory else Path(".vetlayer")
        if over_http:
            raise _over_http(
                upstream_url,
                listen,
                rewrite_host,
                allow_origin or [],
                allow_host or [],
                max_body_mb or [],
                where,
                require_guard,
                allow_anonymous,
            )
        # The config is read before the upstream is started and before anything is recorded,
        # and a config the proxy cannot honor stops it even when --stdio is given. A file with
        # a [guard] table gives `config.guard`, and the relay below then guards the session.
        try:
            config = load_config(where, require_guard=require_guard)
            if config.max_total_bytes is not None:
                raise ConfigError("max_total_mb_stdio")
            if config.require_recording:
                raise ConfigError("require_recording_stdio")
        except ConfigError as exc:
            raise _refuse_with(str(exc)) from None
        if not stdio:
            raise _refuse("usage")
        try:
            argv = parse_command(stdio[0])
        except SurfaceError as exc:
            raise _refuse_with(f"vetlayer proxy: {exc}") from None
        if not _streams_open():
            raise _refuse("streams_closed")
        outcome = proxy_stdio.relay_stdio(
            argv,
            0,
            1,
            where,
            allowlist=config.allowlist,
            max_file_bytes=config.max_file_bytes,
            guard=config.guard,
        )
        raise typer.Exit(outcome.code)
    except KeyboardInterrupt:
        raise typer.Exit(130) from None


@app.command(hidden=True)
def reindex(
    directory: Annotated[
        Path,
        typer.Option("--dir", metavar="PATH", help="The recording directory."),
    ] = Path(".vetlayer"),
) -> None:
    """Rebuild the index from the recorded sessions.

    Reads <PATH>/sessions/*.jsonl and writes <PATH>/index.db, replacing the old index only when
    the new one is complete. Prints counts only. Exits 0 when the index was built, whatever
    files were skipped, and 2 when the directory cannot be read or the index cannot be written.
    """
    try:
        result = rebuild_index(directory)
    except ReindexError as exc:
        typer.echo(f"vetlayer: {exc}", err=True)
        raise typer.Exit(2) from None
    typer.echo(f"sessions indexed: {result.sessions}")
    typer.echo(f"files skipped: {result.files_skipped}")
    typer.echo(f"lines skipped: {result.lines_skipped}")
    typer.echo(f"calls: {result.calls}")
    typer.echo(f"distinct tools: {result.tools}")
    if result.over_cap:
        typer.echo(f"vetlayer: {OVER_CAP}", err=True)


def _now() -> datetime:
    return datetime.now(UTC)


@app.command(hidden=True)
def report(
    directory: Annotated[
        Path,
        typer.Option("--dir", metavar="PATH", readable=False, help="The recording directory."),
    ] = Path(".vetlayer"),
    since: Annotated[
        str | None,
        typer.Option(
            "--since",
            metavar="WHEN",
            help="Only sessions whose last event is at or after this: YYYY-MM-DD, "
            "YYYY-MM-DDTHH:MM:SSZ, or Nd / Nh before now.",
        ),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print one JSON object instead of text.")
    ] = False,
    # Hidden, so the help does not name it: with NAME, every section counts only the sessions whose
    # recorded client name is exactly NAME and one line counts the sessions with no recorded
    # client. Given once; a repeat is refused below.
    client: Annotated[
        list[str] | None,
        typer.Option(
            "--client",
            metavar="NAME",
            hidden=True,
            help="Only sessions whose recorded client name is exactly NAME.",
        ),
    ] = None,
) -> None:
    """Print what the recorded sessions show, read from the index.

    Rebuilds <PATH>/index.db first when it is missing, older than the session files, or built from
    session files of other names, sizes or permissions. Prints totals, calls per tool, the most
    frequent pairs and triples of calls, sessions whose last recorded tool call returned an error,
    calls to write tools with no earlier read, tools listed and never called, repeated identical
    calls, and the pairing of responses with requests (the sessions in which it stopped and the
    responses recorded as unpaired), and what the guard held, confirmed and refused in the sessions
    recorded with it on. A session is in the window when its last recorded event is at or after
    --since, and is then counted whole. When the folder holds more session files than the index
    reads, one line on stderr gives both counts. When the index left out session files that could
    not be read as a recording, one line on stderr gives their number and the number of files the
    index reads. Exits 0 when the report was made and 2 when the directory or the index cannot be
    used or --since is not accepted.
    """
    if client is not None and len(client) > 1:
        typer.echo("vetlayer: --client may be given once.", err=True)
        raise typer.Exit(2)
    try:
        result = make_report(directory, since, _now(), client[0] if client else None)
    except ReportError as exc:
        typer.echo(f"vetlayer: {exc}", err=True)
        raise typer.Exit(2) from None
    if result.session_files > result.session_files_read:
        typer.echo(over_cap_line(result.session_files, result.session_files_read), err=True)
    if result.session_files_left_out:
        typer.echo(
            files_left_out_line(result.session_files_left_out, result.session_files_read),
            err=True,
        )
    left_out = result.skipped + (result.ids_left_out if as_json else 0)
    if left_out:
        typer.echo(left_out_line(left_out), err=True)
    typer.echo(render_json(result.data) if as_json else render_text(result.data), nl=False)


playbook_app = typer.Typer(
    help="Check a playbook file against a server's tool list and the recorded sessions.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
)
app.add_typer(playbook_app, name="playbook", hidden=True)


def _playbook_summary(findings: list[Finding], fail_on: str) -> str:
    if findings:
        noun = "finding" if len(findings) == 1 else "findings"
        head = f"{len(findings)} {noun}: {_tally(findings)}."
    else:
        head = "No findings."
    code = exit_code(findings, fail_on)
    return f"{head} Exit code {code}: {EXIT_REASONS[(fail_on, code)]}."


def _sessions_sentence(following: int, total: int, left_out: int) -> str:
    noun = "session" if total == 1 else "sessions"
    rest = "; calls that the guard held or refused are not counted" if left_out else ""
    return (
        f"{following} of {total} recorded {noun} called the listed tools in the listed order "
        f"(other calls may come between{rest})."
    )


def _tools_noun(count: int) -> str:
    return "tool" if count == 1 else "tools"


def _playbook_text(
    name: str,
    listed: int,
    found: int,
    findings: list[Finding],
    sessions: Counted | None,
    fail_on: str,
) -> str:
    lines = [f"{name}: {listed} {_tools_noun(listed)} listed, {found} found on the server", ""]
    if findings:
        title = next(rule.title for rule in NOT_RUN if rule.id == "R13")
        lines.append(f"R13  {title}  ({_tally(findings)})")
        lines.extend(_finding_line(found_one) for found_one in findings)
        lines.append("")
    if sessions is not None:
        lines.extend(
            [_sessions_sentence(sessions.following, sessions.total, sessions.left_out), ""]
        )
    lines.append(_playbook_summary(findings, fail_on))
    return "\n".join(lines) + "\n"


def _playbook_json(
    name: str | None,
    listed: int,
    found: int,
    findings: list[Finding],
    sessions: Counted | None,
) -> str:
    followed = None
    if sessions is not None:
        followed = {"following": sessions.following, "total": sessions.total}
    data = {
        "playbook": {"name": name, "tools_listed": listed, "tools_found": found},
        "findings": [item.model_dump(mode="json") for item in findings],
        "sessions": followed,
    }
    return json.dumps(data, indent=2) + "\n"


def _parsed_headers(header: list[str] | None) -> list[tuple[str, str]]:
    """The headers that parse; one that does not is left out, as nothing was sent with it."""
    headers: list[tuple[str, str]] = []
    for item in header or []:
        try:
            headers.append(parse_header(item))
        except SurfaceError:
            continue
    return headers


def _refuse_playbook(text: str, headers: list[tuple[str, str]]) -> typer.Exit:
    """Print a refusal, or the header notice when the text repeats a header value, and give the
    exit 2."""
    typer.echo(ECHOED_HEADER_MESSAGE if _repeats_header(headers, text) else text, err=True)
    return typer.Exit(2)


@playbook_app.command(
    "test", context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def playbook_test(
    ctx: typer.Context,
    path: Annotated[str, typer.Argument(metavar="FILE", help="The playbook file.")],
    stdio: Annotated[
        list[str] | None,
        typer.Option(
            "--stdio", metavar="COMMAND", help="Command that starts the MCP server over stdio."
        ),
    ] = None,
    file: Annotated[
        list[str] | None,
        typer.Option(
            "--file",
            metavar="PATH",
            help="Saved tools/list JSON file to read instead of starting a server.",
        ),
    ] = None,
    url: Annotated[
        list[str] | None,
        typer.Option(
            "--url",
            metavar="URL",
            help="Streamable HTTP endpoint of the MCP server (http:// or https://).",
        ),
    ] = None,
    header: Annotated[
        list[str] | None,
        typer.Option(
            "--header",
            metavar="'NAME: VALUE'",
            help="HTTP header sent on every request to --url; repeat for more. Quote it.",
        ),
    ] = None,
    timeout: float = typer.Option(
        30.0,
        "--timeout",
        callback=_positive,
        help="Seconds to wait for the server before giving up (--stdio and --url).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print one JSON object instead of text."),
    fail_on: Annotated[
        FailOn,
        typer.Option(
            "--fail-on", case_sensitive=True, help="Lowest severity that makes the exit code 1."
        ),
    ] = FailOn.critical,
    directory: Annotated[
        Path | None,
        typer.Option(
            "--dir",
            metavar="PATH",
            readable=False,
            help="A recording directory: count the sessions that called the listed tools in order. "
            "Calls the guard held or refused are not counted.",
        ),
    ] = None,
) -> None:
    """Check a playbook against a server and, with --dir, against recorded sessions.

    The playbook is a Markdown file with YAML front matter: name, description and tools (a list of
    tool names). The tool list comes from --file, --stdio or --url as `lint` takes it, and no
    tool is ever called. A tool in the list that the server lacks is critical; a server tool
    named in a code span of the text and missing from the list is a warning. With --dir, prints
    how many recorded sessions called the listed tools in the listed order, other calls allowed
    between; none doing so is not a failure. When the folder holds more session files than the
    index reads, one line on stderr gives both counts. When the index left out session files that
    could not be read as a recording, one line on stderr gives their number and the number of
    files the index reads. Exits 1 when a finding is critical (with --fail-on warning, also a
    warning), 2 when the file, the server or the recording directory cannot be used or the
    recording directory has no recorded session, otherwise 0.
    """
    if ctx.args:
        raise typer.BadParameter(
            "unexpected extra arguments or an unknown option; check the option names, "
            "and if a --header or --stdio value has spaces, put it in quotes."
        )
    _check_sources(stdio, file, url, header)
    try:
        book = load_playbook(path)
    except PlaybookError as exc:
        raise _refuse_playbook(str(exc), _parsed_headers(header)) from None
    surface, headers = _load_surface(stdio, file, url, header, timeout)
    findings = check(book, surface)
    on_server = {tool.name for tool in surface.tools}
    distinct = set(book.tools)
    listed, found = len(distinct), len(distinct & on_server)
    sessions: Counted | None = None
    if directory is not None:
        try:
            sessions = count_followed(directory, book.tools)
        except ReportError as exc:
            _say_files_of_no_session(exc)
            raise _refuse_playbook(f"vetlayer: {exc}", headers) from None
        if sessions.files > sessions.files_read:
            typer.echo(over_cap_line(sessions.files, sessions.files_read), err=True)
        if sessions.files_left_out:
            typer.echo(files_left_out_line(sessions.files_left_out, sessions.files_read), err=True)
        if sessions.skipped:
            typer.echo(left_out_line(sessions.skipped), err=True)
    shown_name = standing_text(book.name)
    if as_json:
        report = _playbook_json(shown_name, listed, found, findings, sessions)
    else:
        report = _playbook_text(
            shown_name or "playbook", listed, found, findings, sessions, fail_on.value
        )
    if _repeats_header(headers, surface_json(surface), report):
        typer.echo(ECHOED_HEADER_MESSAGE, err=True)
        raise typer.Exit(2)
    typer.echo(report, nl=False)
    raise typer.Exit(exit_code(findings, fail_on.value))
