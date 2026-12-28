"""`vetlayer proxy --require-guard`: the option starts nothing when the config file guards no tool,
and changes nothing when it guards one; and what comes of the option in the places listed here."""

import os
import shlex
import subprocess
import sys

import pytest
from guard_proxy_support import held_token
from proxy_support import WAIT, kill_pid_file, unstyled
from test_cli import plain_env
from test_config import PREFIX, REFUSED, SECRET, put
from test_config_guard import ALL_SENTENCES, BIKE_SHOP, GUARD_REFUSED, guard, marked
from test_proxy_config import (
    CLOSED,
    LINE,
    USAGE,
    assert_refused,
    command_for,
    make_dangling,
    make_directory,
    make_fifo,
    run,
    run_here,
    run_in_process,
)
from test_proxy_guard_config import HELD, NOT_JSON, assert_guarded
from typer.testing import CliRunner

from vetlayer.cli import app
from vetlayer.config import (
    CONFIG_ERRORS,
    GUARD_CONFIG_ERRORS,
    REQUIRE_GUARD_ERRORS,
    Config,
    ConfigError,
    load_config,
)

OPTION = "--require-guard"
GIVEN = PREFIX + "--require-guard is given and "
REQUIRED = {
    "require_guard_no_file": GIVEN + "there is no config.toml in the --dir folder.",
    "require_guard_no_table": GIVEN + "config.toml has no [guard] table.",
    "require_guard_no_tools": GIVEN + "[guard] in config.toml lists no tools.",
}
IN_DIR = (
    PREFIX + "--require-guard was read as part of the value of --dir; give --dir a folder, and "
    "--require-guard as a word of its own.\n"
)
IN_STDIO = (
    PREFIX + "--require-guard is inside the --stdio command, where it would go to the server; put "
    "it outside the quotes.\n"
)
UNBALANCED = (
    PREFIX + "Could not parse the server command (unbalanced quotes); check it and try again.\n"
)

NO_TABLE = [
    "",
    "# [guard]\n",
    "[record]\nmax_file_mb = 8\n",
    '[record]\nkeep = ["guard:args.guard"]\n',
]
NO_TOOLS = [
    "[guard]\n",
    "guard = {}\n",
    guard("tools = []"),
    guard("max_calls = 1"),
    guard("tools = []", "expires_s = 30", "max_calls = 1", 'token_param = "ok"'),
    "[guard.proposal]\n",
    "[guard.idempotency]\n",
    "[record]\nmax_file_mb = 8\n[guard]\n",
]
UNGUARDED = [
    (None, "require_guard_no_file"),
    *((text, "require_guard_no_table") for text in NO_TABLE),
    *((text, "require_guard_no_tools") for text in NO_TOOLS),
]
# The command takes a second for each run, so it is given one file for each sentence and the
# file that sets another key of the table.
THROUGH_THE_COMMAND = [
    (None, "require_guard_no_file"),
    ("[record]\nmax_file_mb = 8\n", "require_guard_no_table"),
    (guard("tools = []"), "require_guard_no_tools"),
    (guard("max_calls = 1"), "require_guard_no_tools"),
]


def required_key(directory) -> str:
    with pytest.raises(ConfigError) as caught:
        load_config(directory, require_guard=True)
    return caught.value.key


# What the loader refuses


def test_the_table_of_sentences_is_the_one_in_these_tests():
    assert dict(REQUIRE_GUARD_ERRORS) == REQUIRED
    assert not set(REQUIRE_GUARD_ERRORS) & (set(CONFIG_ERRORS) | set(GUARD_CONFIG_ERRORS))
    for key, text in REQUIRED.items():
        assert str(ConfigError(key)) == text and ConfigError(key).key == key


@pytest.mark.parametrize(("text", "key"), UNGUARDED)
def test_a_file_that_guards_no_tool_is_refused_when_the_guard_is_required(tmp_path, text, key):
    directory = tmp_path if text is None else put(tmp_path, text)
    assert required_key(directory) == key
    # Without the option the same folder is read as ever.
    assert not getattr(load_config(directory).guard, "tools", None)


def test_every_place_without_a_config_file_is_refused_when_the_guard_is_required(tmp_path):
    a_file = tmp_path / "file"
    a_file.write_text(BIKE_SHOP)
    for directory in (tmp_path, tmp_path / "absent", a_file):
        assert required_key(directory) == "require_guard_no_file"
        assert load_config(directory) == Config()


@pytest.mark.parametrize(
    ("make", "key"),
    [(make_directory, "not_regular"), (make_fifo, "not_regular"), (make_dangling, "unreadable")],
)
def test_a_config_path_that_is_not_a_readable_file_keeps_its_sentence(tmp_path, make, key):
    make(tmp_path / "config.toml")
    assert required_key(tmp_path) == key


def test_a_file_refused_for_what_it_holds_keeps_its_sentence(tmp_path):
    rows = [*REFUSED, *((text, key) for text, key, _ in GUARD_REFUSED)]
    assert len(rows) > 100
    for text, key in rows:
        assert required_key(put(tmp_path, text)) == key


@pytest.mark.parametrize("text", [guard('tools = ["delete_ticket"]'), marked(), BIKE_SHOP])
def test_a_file_that_guards_a_tool_is_read_the_same_when_the_guard_is_required(tmp_path, text):
    directory = put(tmp_path, text)
    found = load_config(directory, require_guard=True)
    assert found.guard.tools and found == load_config(directory)


# What the command refuses: nothing is started, recorded or made


@pytest.mark.parametrize(("text", "key"), THROUGH_THE_COMMAND)
def test_without_a_guarded_tool_the_proxy_does_not_start_the_server(tmp_path, text, key):
    ran = run(tmp_path, text, OPTION, "--stdio", command_for("echo", SECRET), data=LINE)
    assert_refused(ran, REQUIRED[key])
    left = [] if text is None else ["config.toml"]
    assert [path.name for path in ran.directory.iterdir()] == left


@pytest.mark.parametrize(("text", "key"), THROUGH_THE_COMMAND)
def test_without_the_option_the_same_folder_starts_the_same_server(tmp_path, text, key):
    ran = run(tmp_path, text, "--stdio", command_for("echo", SECRET), data=LINE)
    assert ran.code == 0 and ran.out == LINE and ran.err == b""
    assert ran.started
    assert (ran.directory / "sessions").is_dir()


@pytest.mark.parametrize("make", ["absent", "file"])
def test_a_dir_that_is_absent_or_a_file_starts_nothing_and_is_not_made(tmp_path, make):
    directory = tmp_path / SECRET
    if make == "file":
        directory.write_text(BIKE_SHOP)
    done, started = run_here(
        tmp_path, "--dir", str(directory), OPTION, "--stdio", command_for("echo"), data=LINE
    )
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == REQUIRED["require_guard_no_file"] + "\n"
    assert not started
    assert directory.exists() == (make == "file")


def test_the_default_folder_without_a_config_file_starts_nothing(tmp_path):
    done, started = run_here(tmp_path, OPTION, "--stdio", command_for("echo"), data=LINE)
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == REQUIRED["require_guard_no_file"] + "\n"
    assert not started
    assert list(tmp_path.iterdir()) == []


# The tests above look for a trace that the server leaves once it runs. These look at the call that
# starts it, in this process, so a server that is stopped before it leaves a trace is seen too.


@pytest.fixture
def starts(monkeypatch) -> list[list[str]]:
    """The command of every process that is started, none of which runs: each is not found."""
    seen: list[list[str]] = []

    def popen(argv, *args, **options):
        seen.append(argv)
        raise FileNotFoundError

    monkeypatch.setattr("vetlayer.proxy.stdio.subprocess.Popen", popen)
    return seen


def invoke(tmp_path, text: str | None, *args: str, command: str = "server word"):
    directory = tmp_path / "absent" if text is None else put(tmp_path, text)
    words = ["proxy", "--dir", str(directory), "--stdio", command, *args]
    return CliRunner().invoke(app, words)


@pytest.mark.parametrize(("text", "key"), UNGUARDED)
def test_without_a_guarded_tool_no_process_is_started(tmp_path, starts, text, key):
    result = invoke(tmp_path, text, OPTION)
    assert starts == []
    assert (result.exit_code, result.stdout) == (2, "")
    assert result.stderr == REQUIRED[key] + "\n"


@pytest.mark.parametrize(
    ("text", "args"), [(BIKE_SHOP, [OPTION]), *((text, []) for text, _ in UNGUARDED)]
)
def test_with_a_guarded_tool_or_without_the_option_the_server_is_started(
    tmp_path, starts, text, args
):
    invoke(tmp_path, text, *args)
    assert starts == [["server", "word"]]


# The order of the refusals


def test_the_usage_refusal_comes_before_the_guard_is_looked_for(tmp_path):
    ran = run(tmp_path, None, OPTION, "--stdio", "a", "--stdio", "b")
    assert_refused(ran, USAGE.rstrip("\n"))


def test_a_refused_file_is_refused_with_its_own_sentence_first(tmp_path):
    ran = run(tmp_path, f"{SECRET} = 1\n", OPTION, "--stdio", command_for("echo"))
    assert_refused(ran, ALL_SENTENCES["unknown_table"])


def test_a_guard_that_is_missing_is_refused_before_a_missing_or_refused_stdio(tmp_path, proxy_here):
    for args in ([], ["--stdio", ""], ["--stdio", f"TOKEN={SECRET} python"]):
        ran = run_in_process(proxy_here, tmp_path, None, OPTION, *args)
        assert_refused(ran, REQUIRED["require_guard_no_file"])


def test_with_a_guard_a_missing_stdio_is_the_usage_refusal(tmp_path):
    assert_refused(run(tmp_path, BIKE_SHOP, OPTION), USAGE.rstrip("\n"))


def test_the_option_in_the_value_of_dir_is_refused_after_usage_and_before_the_config(
    tmp_path, proxy_here
):
    folder = tmp_path / f"d {OPTION}"
    folder.mkdir()
    (folder / "config.toml").write_text(f"{SECRET} = 1\n")
    for args, expected in (
        (["--stdio", "a", "--stdio", "b"], USAGE),
        (["--stdio", "a", "extra"], USAGE),
        (["--stdio", "a"], IN_DIR),
        ([], IN_DIR),
    ):
        done = proxy_here("--dir", f"d {OPTION}", *args)
        assert (done.returncode, done.stdout, done.stderr.decode()) == (2, b"", expected)


def test_the_option_in_the_server_command_is_refused_after_usage_and_before_the_config(
    tmp_path, proxy_here
):
    inside = f"a {OPTION}"
    for args, expected in (
        (["--stdio", inside, "--stdio", "b"], USAGE),
        (["--stdio", inside, "extra"], USAGE),
        (["--stdio", inside], IN_STDIO),
        (["--stdio", inside, OPTION], IN_STDIO),
    ):
        ran = run_in_process(proxy_here, tmp_path, f"{SECRET} = 1\n", *args)
        assert_refused(ran, expected.rstrip("\n"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [(None, REQUIRED["require_guard_no_file"] + "\n"), (BIKE_SHOP, CLOSED)],
)
def test_a_guard_that_is_missing_is_refused_before_the_streams_are_checked(
    tmp_path, text, expected
):
    if text is not None:
        (tmp_path / ".vetlayer").mkdir()
        (tmp_path / ".vetlayer" / "config.toml").write_text(text)
    done, _ = run_here(tmp_path, OPTION, "--stdio", "x", shell="<&-")
    assert done.returncode == 2
    assert done.stderr.decode() == expected


# What comes of the option in each of the command lines listed here: the guard is required, or
# nothing starts. A word of the server command that only holds the text of the option is the
# server's: it is started, without a guard, as the tests of `NOT_THE_OPTION` show. `SERVER` stands
# for a command that leaves a trace when it is started. The lists of refused command lines run in
# this process, where a start is seen at the call that makes it; some of each run as a command.

SERVER = "{server}"
STDIO = ["--stdio", SERVER]
REQUIRES = [
    [OPTION, *STDIO, "--dir", "d"],
    [*STDIO, OPTION, "--dir", "d"],
    [*STDIO, "--dir", "d", OPTION],
    ["--dir=d", f"--stdio={SERVER}", OPTION],
    [OPTION, *STDIO, "--dir", "d", OPTION],
    # `--` is the folder here, so what follows is still read as an option.
    ["--dir", "--", OPTION, *STDIO],
]
# The parser gives the option to `--dir`, as when a variable between the two is unset, or it is in
# one word with the folder, as when both are quoted together.
DIR_REFUSED = [
    ["--dir", OPTION, *STDIO],
    [*STDIO, "--dir", OPTION],
    [f"--dir={OPTION}", *STDIO],
    ["--dir", f"{OPTION}=true", *STDIO],
    ["--dir", f"{OPTION}=false", *STDIO],
    ["--dir", f"d {OPTION}", *STDIO],
    [f"--dir=d {OPTION}", *STDIO],
    ["--dir", f"{OPTION} ", *STDIO],
    ["--dir", f" {OPTION}", *STDIO],
    ["--dir", f"{OPTION} --stdio x", *STDIO],
    ["--dir", f"d\t{OPTION}=true", *STDIO],
    # With a character that cannot be seen, as a paste from a page may leave it.
    ["--dir", f"\u200b{OPTION}", *STDIO],
    ["--dir", f"{OPTION}\u200b", *STDIO],
    ["--dir", "--require\u200b-guard", *STDIO],
    ["--dir", f"\ufeff{OPTION}", *STDIO],
    ["--dir", f"\u200b{OPTION}\u200b=true", *STDIO],
    ["--dir", f"d \u200b{OPTION}", *STDIO],
    ["--dir", f"d\u2028{OPTION}", *STDIO],
    ["--dir", "--require\u2028-guard", *STDIO],
    ["--dir", "d --require\n-guard=true", *STDIO],
]
# Server commands that hold the option as a word of its own, for the splitter or for a reader.
INSIDE = [
    OPTION,
    f"{OPTION}=true",
    f"{OPTION} x",
    f"{OPTION} {SERVER}",
    f"{SERVER} {OPTION}",
    f"{SERVER} {OPTION} x",
    f"{SERVER} {OPTION} {OPTION}",
    f"{SERVER} -- {OPTION}",
    f"{SERVER} {OPTION}=",
    f"{SERVER} {OPTION}=false",
    f"{SERVER} {OPTION}={SECRET}",
    f"{SERVER}\t{OPTION}\n",
    # Quoted.
    f"{SERVER} '{OPTION}'",
    f'{SERVER} "{OPTION}"',
    rf"{SERVER} --require-\guard",
    f'{SERVER} --require-"guard"',
    f"{SERVER} '{OPTION}={SECRET} b'",
    # White space that the splitter leaves at an end of the word: quoted, not known to it, or a
    # newline after a backslash, as in a command of several lines inside single quotes.
    f"{SERVER} ' {OPTION}'",
    f"{SERVER} '{OPTION} '",
    f"{SERVER} \u00a0{OPTION}",
    f"{SERVER} {OPTION}\u00a0",
    f"{SERVER} \f{OPTION}",
    f"{SERVER} \\\n{OPTION}",
    f"{SERVER} \\\n{OPTION}=true",
    # White space that the splitter does not know, as the only thing between two words.
    f"{SERVER} x\u00a0{OPTION}",
    f"{SERVER} x\u00a0{OPTION}=true",
    f"{SERVER} x\u202f{OPTION}",
    f"{SERVER} x\u3000{OPTION}",
    f"{SERVER} x\f{OPTION}",
    f"{SERVER} x\u2028{OPTION}",
    f"{SERVER} {OPTION}\u00a0x",
    f"{SERVER} x\u00a0\u200b{OPTION}",
    # A line end that a backslash or quotes keep inside the word.
    f"{SERVER} x\\\n{OPTION}",
    f"{SERVER} x\\\r{OPTION}=true",
    f"{SERVER} 'x\n{OPTION}\ny'",
    # White space that cannot be shown, inside the option.
    f"{SERVER} --require\\\n-guard",
    f"{SERVER} --require-\\\nguard",
    f"{SERVER} '--require\n-guard'",
    f"{SERVER} --require\u2028-guard",
    f"{SERVER} --require\u0085-guard=true",
    # With a character that cannot be seen, alone and next to white space.
    f"{SERVER} \u200b{OPTION}",
    f"{SERVER} {OPTION}\u200b",
    f"{SERVER} --require\u200b-guard",
    f"{SERVER} \ufeff{OPTION}",
    f"{SERVER} \u200b{OPTION}\u200b=true",
    f"{SERVER} \u200b\u00a0{OPTION}",
    # `#` starts no comment for the splitter, so what follows it would go to the server.
    f"{SERVER} # {OPTION}",
    # The first word is one that no command may have.
    f"TOKEN={SECRET} server {OPTION}",
    f"https://{SECRET}.example/mcp {OPTION}",
    f"'' {OPTION}",
]
# Server commands of which no word is the option, though one holds its text or white space.
NOT_THE_OPTION = [
    f"{SERVER} {OPTION}-x",
    f"{SERVER} x{OPTION}",
    f"{SERVER} ./{OPTION}",
    f"{SERVER} ./\u200b{OPTION}",
    f"{SERVER} --x={OPTION}",
    f"{SERVER} 'a {OPTION}'",
    f"{SERVER} 'a\t{OPTION}'",
    f"{SERVER} 'a\nb {OPTION}'",
    f"{SERVER} x\u00a0y\u3000z",
    f"sh -c 'exec \"$@\" {OPTION}' sh {SERVER}",
]
USAGE_REFUSED = [
    # Two options in one word.
    [f"--dir d {OPTION}", *STDIO],
    [f"{OPTION} {STDIO[0]}", SERVER],
    # Misspelled, negated, or with a value in the next word.
    ["--require-gaurd", *STDIO],
    ["--require-guar", *STDIO],
    ["--require_guard", *STDIO],
    ["--Require-Guard", *STDIO],
    ["-require-guard", *STDIO],
    ["\u2014require-guard", *STDIO],
    ["require-guard", *STDIO],
    ["--no-require-guard", *STDIO],
    [OPTION, "false", *STDIO],
    [*STDIO, OPTION, "true"],
    # After `--`, where every word is an argument.
    [*STDIO, "--", OPTION],
    ["--dir", "d", *STDIO, "--", OPTION],
]
# Refused by the parser, with a sentence that names the option and not the value.
PARSER_REFUSED = [
    [f"{OPTION}=false", *STDIO],
    [f"{OPTION}=true", *STDIO],
    [f"{OPTION}=", *STDIO],
    [f"{OPTION}={SECRET}", *STDIO],
    [*STDIO, "--dir", "d", f"{OPTION}={SECRET}"],
    [OPTION, f"{OPTION}={SECRET}", *STDIO],
    [OPTION, "--stdio"],
    [*STDIO, OPTION, "--dir"],
]


def with_server(args: list[str]) -> list[str]:
    """`args` with a server marked with a planted word."""
    server = command_for("echo", SECRET)
    return [word.replace(SERVER, server) for word in args]


def give(tmp_path, args: list[str]):
    """Run the command in an empty folder."""
    done, started = run_here(tmp_path, *with_server(args), data=LINE)
    assert SECRET.encode() not in unstyled(done.stdout + done.stderr)
    return done, started


def give_in_process(proxy_here, args: list[str]):
    """`give` without a process of its own, for a command line that is refused."""
    done = proxy_here(*with_server(args))
    assert SECRET.encode() not in unstyled(done.stdout + done.stderr)
    return done, bool(proxy_here.starts)


# A plain line and, where the value is looked into, one with a character that is not ASCII, which
# the shell and the interpreter decode.
AS_A_COMMAND = [
    (REQUIRES[0], REQUIRED["require_guard_no_file"] + "\n"),
    (["--require-gaurd", *STDIO], USAGE),
    (["\u2014require-guard", *STDIO], USAGE),
    (["--dir", OPTION, *STDIO], IN_DIR),
    (["--dir", f"d\u2028{OPTION}", *STDIO], IN_DIR),
    (["--stdio", f"{SERVER} {OPTION}"], IN_STDIO),
    (["--stdio", f"{SERVER} x\u00a0{OPTION}={SECRET}"], IN_STDIO),
    ([f"{OPTION}={SECRET}", *STDIO], None),
    (["--stdio", f"{SERVER} {OPTION} 'x"], UNBALANCED),
]


@pytest.mark.parametrize(("args", "expected"), AS_A_COMMAND)
def test_some_of_each_refusal_stop_a_proxy_started_as_a_command(tmp_path, args, expected):
    done, started = give(tmp_path, args)
    assert not started
    assert (done.returncode, done.stdout) == (2, b"")
    if expected is None:  # the parser's own words
        assert OPTION.encode() in unstyled(done.stderr)
    else:
        assert done.stderr.decode() == expected
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("args", REQUIRES)
def test_wherever_the_option_stands_the_guard_is_required(tmp_path, proxy_here, args):
    done, started = give_in_process(proxy_here, args)
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == REQUIRED["require_guard_no_file"] + "\n"
    assert not started
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("args", USAGE_REFUSED)
def test_an_option_the_proxy_does_not_know_there_is_the_usage_refusal(tmp_path, proxy_here, args):
    done, started = give_in_process(proxy_here, args)
    assert not started
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == USAGE
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("args", DIR_REFUSED)
def test_the_option_in_the_value_of_dir_is_refused_with_a_sentence_that_says_so(
    tmp_path, proxy_here, args
):
    done, started = give_in_process(proxy_here, args)
    assert not started
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == IN_DIR
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("text", [None, BIKE_SHOP])
@pytest.mark.parametrize("command", INSIDE)
def test_the_option_inside_the_server_command_starts_nothing(tmp_path, proxy_here, command, text):
    folder = tmp_path / ".vetlayer"
    if text is not None:
        folder.mkdir()
        (folder / "config.toml").write_text(text)
    done, started = give_in_process(proxy_here, ["--stdio", command])
    assert not started
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == IN_STDIO
    left = [] if text is None else [folder, folder / "config.toml"]
    assert sorted(tmp_path.rglob("*")) == left


@pytest.mark.parametrize("args", [[], [OPTION]])
@pytest.mark.parametrize("text", [None, BIKE_SHOP])
@pytest.mark.parametrize("command", INSIDE)
def test_the_option_inside_the_server_command_starts_no_process(
    tmp_path, starts, command, text, args
):
    result = invoke(tmp_path, text, *args, command=command.replace(SERVER, "server word"))
    assert starts == []
    assert (result.exit_code, result.stdout, result.stderr) == (2, "", IN_STDIO)
    assert not list(tmp_path.rglob("sessions")) and not list(tmp_path.rglob("salt"))


@pytest.mark.parametrize("command", NOT_THE_OPTION)
def test_a_word_that_only_holds_the_text_of_the_option_goes_to_the_server(tmp_path, command):
    done, started = give(tmp_path, ["--stdio", command])
    assert started and (done.returncode, done.stdout, done.stderr) == (0, LINE, b"")


@pytest.mark.parametrize("command", NOT_THE_OPTION)
def test_a_command_without_the_option_is_started_word_for_word(tmp_path, starts, command):
    command = command.replace(SERVER, "server word")
    invoke(tmp_path, BIKE_SHOP, OPTION, command=command)
    assert starts == [shlex.split(command)]


def test_limit_a_blank_that_is_not_white_space_hides_the_option(tmp_path):
    # U+3164 shows as a blank and is a letter to Unicode: it does not stand between two words.
    done, started = give(tmp_path, ["--stdio", f"{SERVER} x\u3164{OPTION}"])
    assert started and (done.returncode, done.stdout, done.stderr) == (0, LINE, b"")


def test_a_command_that_cannot_be_split_keeps_its_refusal(tmp_path, starts):
    command = f"server {OPTION} {SECRET} 'x"
    for text, args, expected in (
        (None, [], UNBALANCED),
        (None, [OPTION], REQUIRED["require_guard_no_file"] + "\n"),
        (BIKE_SHOP, [OPTION], UNBALANCED),
    ):
        result = invoke(tmp_path, text, *args, command=command)
        assert (result.exit_code, result.stdout, result.stderr) == (2, "", expected)
    assert starts == []


@pytest.mark.parametrize("args", PARSER_REFUSED)
def test_an_option_the_parser_refuses_starts_nothing_and_repeats_no_value(
    tmp_path, proxy_here, args
):
    done, started = give_in_process(proxy_here, args)
    assert not started
    assert (done.returncode, done.stdout) == (2, b"")
    said = unstyled(done.stderr)
    assert b"false" not in said and b"true" not in said
    assert list(tmp_path.iterdir()) == []


def test_the_option_before_the_command_name_starts_nothing(tmp_path):
    pid = tmp_path / "upstream.pid"
    try:
        done = subprocess.run(
            [sys.executable, "-m", "vetlayer", OPTION, "proxy", "--stdio", command_for("echo")],
            input=LINE,
            capture_output=True,
            env={**os.environ, "PROXY_PID_FILE": str(pid)},
            timeout=WAIT,
        )
    finally:
        kill_pid_file(pid)
    assert not pid.exists(), "the server was started"
    assert (done.returncode, done.stdout) == (2, b"")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("folder", [f"./{OPTION}", f"./\u200b{OPTION}"])
def test_a_folder_whose_path_only_holds_the_name_of_the_option_is_a_folder(tmp_path, folder):
    done, started = give(tmp_path, ["--dir", folder, *STDIO])
    assert started and (done.returncode, done.stdout, done.stderr) == (0, LINE, b"")
    done, _ = give(tmp_path, ["--dir", folder, OPTION, *STDIO])
    assert done.stderr.decode() == REQUIRED["require_guard_no_file"] + "\n"


def test_the_option_is_hidden_from_the_help_and_has_no_negative_form():
    shown = subprocess.run(
        [sys.executable, "-m", "vetlayer", "proxy", "--help"],
        capture_output=True,
        timeout=WAIT,
        env=plain_env(),
    )
    assert shown.returncode == 0
    assert b"--stdio" in shown.stdout and b"require-guard" not in shown.stdout


# With a guarded tool the session is the one the file alone gives


@pytest.mark.parametrize("args", [[OPTION], [OPTION, OPTION]])
def test_with_the_option_a_call_of_a_guarded_tool_is_held(tmp_path, args):
    ran = run(tmp_path, BIKE_SHOP, *args, "--stdio", command_for("echo"), data=LINE + HELD + LINE)
    assert ran.code == 0 and ran.err == b"" and ran.started
    lines = ran.out.splitlines(keepends=True)
    (answer,) = [line for line in lines if line != LINE]
    held_token(answer, 1)
    assert len(lines) == 3
    assert (ran.directory / "sessions").is_dir()


def test_with_the_option_the_default_folder_guards_the_session(tmp_path):
    folder = tmp_path / ".vetlayer"
    folder.mkdir()
    (folder / "config.toml").write_text(BIKE_SHOP)
    server = command_for("echo")
    done, started = run_here(tmp_path, "--stdio", server, OPTION, data=LINE + NOT_JSON + LINE)
    assert started
    assert_guarded(done.returncode, done.stdout, done.stderr)


@pytest.mark.parametrize("text", [marked(), BIKE_SHOP])
def test_the_relay_gets_the_same_arguments_with_and_without_the_option(tmp_path, monkeypatch, text):
    calls = []

    class Done:
        code = 0

    def relay(*args, **options):
        calls.append((args, options))
        return Done()

    monkeypatch.setattr("vetlayer.proxy.stdio.relay_stdio", relay)
    words = ["proxy", "--dir", str(put(tmp_path, text)), "--stdio", "server word"]
    for given in ([], [OPTION]):
        assert CliRunner().invoke(app, [*words, *given]).exit_code == 0
    without, with_option = calls
    assert with_option == without
    assert with_option[1]["guard"].tools
