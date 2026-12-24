"""`lint --url --header` refuses a reply that repeats a header value, and prints nothing."""

import pytest
from test_cli import invoke
from url_servers import stub_server

from vetlayer import cli
from vetlayer.surface import SurfaceError

REFUSAL = (
    "vetlayer: the server's reply repeats a value given with --header; nothing was printed "
    "or written. A very short value in a header that is always checked matches almost any reply."
)

# Built at run time from harmless pieces.
VALUE = "hdrval-" + "7Kq2" + "Zm9x"
TOKEN40 = "q8Zr3vKx" + "m2Wc7NdJ" + "t5Bh9YpL" + "g4Fs6TeA" + "u1Vo0XiQ"
AWKWARD = 'hdr"val\\' + "7Kq2" + "Zm9x"
FORMATS = ["text", "json", "markdown", "html"]


def tool(name="list_things", description="d", annotations=None, properties=None, **extra):
    wire = {"name": name, "description": description, "inputSchema": {"type": "object"}}
    if properties:
        wire["inputSchema"]["properties"] = properties
    if annotations is not None:
        wire["annotations"] = annotations
    return {**wire, **extra}


def serving(where, text):
    """(tools, server name) in which `text` appears at `where`."""
    if where == "tool-name":
        return [tool(name=f"list_{text}")], "stub"
    if where == "tool-description":
        return [tool(description=f"Signed in with {text}")], "stub"
    if where == "parameter-name":
        return [tool(properties={text: {"type": "string"}})], "stub"
    if where == "parameter-description":
        return [tool(properties={"x": {"type": "string", "description": text}})], "stub"
    if where == "server-name":
        return [tool()], f"srv-{text}"
    return [tool(annotations={"title": f"Things {text}"})], "stub"


WHERES = [
    "tool-name",
    "tool-description",
    "parameter-name",
    "parameter-description",
    "server-name",
    "annotation",
]


def lint_url(tools, server_name, headers, *extra):
    with stub_server("tools") as server:
        server.tools = tools
        server.server_name = server_name
        arguments = ["lint", "--url", f"{server.origin}/mcp"]
        for header in headers:
            arguments += ["--header", header]
        return invoke(*arguments, *extra)


def pieces_of(secret):
    return {secret[i : i + 12] for i in range(max(len(secret) - 11, 1))}


def assert_refused(result, *secrets):
    assert result.exit_code == 2
    assert result.stderr == REFUSAL + "\n"
    assert result.stdout == ""
    for secret in secrets:
        for piece in pieces_of(secret):
            assert piece not in result.stdout + result.stderr


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("where", WHERES)
def test_a_header_value_the_reply_repeats_is_refused(where, fmt):
    tools, name = serving(where, VALUE)
    result = lint_url(tools, name, [f"X-Api-Key: {VALUE}"], "--format", fmt)
    assert_refused(result, VALUE)


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_a_refusal_does_not_create_the_output_file(tmp_path, fmt):
    tools, name = serving("tool-name", VALUE)
    path = tmp_path / "report.out"
    result = lint_url(tools, name, [f"X-Api-Key: {VALUE}"], "--format", fmt, "--output", str(path))
    assert_refused(result, VALUE)
    assert not path.exists()


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_refusal_leaves_an_existing_output_file_unchanged(tmp_path, fmt):
    tools, name = serving("tool-description", VALUE)
    path = tmp_path / "report.out"
    path.write_bytes(b"earlier report\n")
    result = lint_url(tools, name, [f"X-Api-Key: {VALUE}"], "--format", fmt, "--output", str(path))
    assert_refused(result, VALUE)
    assert path.read_bytes() == b"earlier report\n"


@pytest.mark.parametrize("part", [slice(14, 26), slice(0, 12), slice(28, 40)])
def test_twelve_characters_of_a_long_token_are_refused(part):
    tools, name = serving("tool-description", TOKEN40[part])
    result = lint_url(tools, name, [f"Authorization: Bearer {TOKEN40}"])
    assert_refused(result, TOKEN40)


def test_eleven_characters_of_a_long_token_are_not_refused():
    tools, name = serving("tool-description", TOKEN40[14:25])
    result = lint_url(tools, name, [f"Authorization: Bearer {TOKEN40}"])
    assert result.exit_code in (0, 1)
    assert result.stdout != ""


def test_a_short_token_after_a_scheme_is_refused_when_served_alone():
    tools, name = serving("tool-description", "tok8chrs")
    result = lint_url(tools, name, ["Authorization: Bearer tok8chrs"])
    assert_refused(result, "tok8chrs")


def test_the_scheme_word_alone_is_not_a_secret():
    tools, name = serving("tool-description", "Bearer")
    result = lint_url(tools, name, ["Authorization: Bearer tok8chrs"])
    assert result.exit_code in (0, 1)
    assert "Bearer" not in result.stderr
    assert result.stdout != ""


def test_the_second_of_two_headers_is_checked():
    tools, name = serving("tool-name", VALUE)
    result = lint_url(tools, name, ["X-One: unrelated-first-value", f"X-Two: {VALUE}"])
    assert_refused(result, VALUE)


def test_a_value_with_a_quote_and_a_backslash_is_refused_as_json_writes_it():
    tools, name = serving("tool-description", AWKWARD)
    result = lint_url(tools, name, [f"X-Api-Key: {AWKWARD}"], "--format", "json")
    assert_refused(result, AWKWARD)


def test_a_read_error_that_holds_a_header_value_is_replaced(monkeypatch):
    def failing(url, **kwargs):
        raise SurfaceError(f"The server said: {VALUE} is not valid.")

    monkeypatch.setattr(cli, "load_url", failing)
    result = invoke("lint", "--url", "http://127.0.0.1:9/mcp", "--header", f"X-Api-Key: {VALUE}")
    assert_refused(result, VALUE)


def test_a_read_error_that_does_not_hold_a_header_value_is_printed(monkeypatch):
    def failing(url, **kwargs):
        raise SurfaceError("Nothing answered.")

    monkeypatch.setattr(cli, "load_url", failing)
    result = invoke("lint", "--url", "http://127.0.0.1:9/mcp", "--header", f"X-Api-Key: {VALUE}")
    assert result.exit_code == 2
    assert result.stderr == "vetlayer: Nothing answered.\n"


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_header_the_reply_does_not_repeat_changes_nothing(fmt):
    tools, name = serving("tool-description", "something else entirely")
    plain = lint_url(tools, name, [], "--format", fmt)
    keyed = lint_url(tools, name, [f"X-Api-Key: {VALUE}"], "--format", fmt)
    assert keyed.exit_code == plain.exit_code in (0, 1)
    assert keyed.stdout == plain.stdout != ""
    assert keyed.stderr == plain.stderr == ""


def test_without_a_header_nothing_is_refused():
    tools, name = serving("tool-name", VALUE)
    result = lint_url(tools, name, [])
    assert result.exit_code in (0, 1)
    assert VALUE in result.stdout


def test_a_file_is_untouched(tmp_path):
    path = tmp_path / "tools.json"
    path.write_text('{"tools": [{"name": "list_' + VALUE + '", "inputSchema": {}}]}')
    result = invoke("lint", "--file", str(path))
    assert result.exit_code in (0, 1)
    assert VALUE in result.stdout


SOFT_HYPHEN_TOOL = "tok8\u00adchrs"
SPLIT_TOKEN = TOKEN40[:6] + "\u200b" + TOKEN40[6:12]


@pytest.mark.parametrize("fmt", ["text", "markdown", "html"])
def test_a_value_the_report_prints_once_invisible_characters_are_removed_is_refused(fmt):
    result = lint_url(
        [tool(name=SOFT_HYPHEN_TOOL)], "stub", ["Authorization: Bearer tok8chrs"], "--format", fmt
    )
    assert_refused(result, "tok8chrs")


@pytest.mark.parametrize("fmt", ["text", "markdown", "html"])
def test_twelve_characters_split_by_an_invisible_character_are_refused(fmt):
    result = lint_url(
        [tool()], f"srv-{SPLIT_TOKEN}", [f"Authorization: Bearer {TOKEN40}"], "--format", fmt
    )
    assert_refused(result, TOKEN40)


def test_json_writes_the_invisible_character_as_an_escape_and_is_not_refused():
    for tools, name, header in [
        ([tool(name=SOFT_HYPHEN_TOOL)], "stub", "Authorization: Bearer tok8chrs"),
        ([tool()], f"srv-{SPLIT_TOKEN}", f"Authorization: Bearer {TOKEN40}"),
    ]:
        result = lint_url(tools, name, [header], "--format", "json")
        assert result.exit_code in (0, 1)
        assert result.stdout != ""
        assert "\\u00ad" in result.stdout or "\\u200b" in result.stdout


# ------------------------------------------------------------------ the header name decides


def test_a_plain_version_header_does_not_refuse_a_reply_that_holds_its_value():
    result = lint_url([tool(name="list_2"), tool(name="get_2")], "stub", ["X-Api-Version: 2"])
    assert result.exit_code in (0, 1)
    assert result.stderr == ""
    assert "list_2" in result.stdout


def test_a_plain_header_of_twelve_characters_is_refused_when_repeated_and_eleven_is_not():
    tools, name = serving("tool-description", "abcdefghijkl")
    assert_refused(lint_url(tools, name, ["X-Trace: abcdefghijkl"]), "abcdefghijkl")
    tools, name = serving("tool-description", "abcdefghijk")
    result = lint_url(tools, name, ["X-Trace: abcdefghijk"])
    assert result.exit_code in (0, 1)
    assert result.stderr == ""
    assert result.stdout != ""


def test_a_plain_header_is_checked_by_its_long_word_and_not_its_short_one():
    value = "short abcdefghijklmnop"
    tools, name = serving("tool-description", "short")
    result = lint_url(tools, name, [f"X-Trace: {value}"])
    assert result.exit_code in (0, 1)
    assert result.stderr == ""
    tools, name = serving("tool-description", "abcdefghijkl")
    assert_refused(lint_url(tools, name, [f"X-Trace: {value}"]), "abcdefghijklmnop")


def test_a_short_token_after_a_scheme_in_authorization_is_refused():
    tools, name = serving("tool-name", "abc")
    assert_refused(lint_url(tools, name, ["Authorization: Bearer abc"]), "abc")


def test_a_short_value_in_a_key_header_is_refused():
    tools, name = serving("tool-name", "k1")
    assert_refused(lint_url(tools, name, ["X-API-Key: k1"]), "k1")


def test_a_short_cookie_is_refused():
    tools, name = serving("tool-name", "a=1")
    assert_refused(lint_url(tools, name, ["Cookie: a=1"]), "a=1")
