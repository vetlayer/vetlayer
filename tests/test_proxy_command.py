"""The one parser of a `--stdio` command, shared by `lint` and `proxy`."""

import pytest

from vetlayer.surface import SurfaceError, parse_command


def test_splits_shell_style_without_a_shell():
    assert parse_command("python 'my server.py' --flag \"a b\"") == [
        "python",
        "my server.py",
        "--flag",
        "a b",
    ]


@pytest.mark.parametrize(
    ("command", "fragment"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("python 'unterminated", "unbalanced quotes"),
        ("https://user:hunter2@example.com/mcp", "looks like a URL"),
        ("TOKEN=hunter2 python server.py", "not an assignment or an option"),
        ("--token=hunter2 python", "not an assignment or an option"),
    ],
)
def test_refusals_say_why_and_never_echo_the_words(command, fragment):
    with pytest.raises(SurfaceError) as caught:
        parse_command(command)
    assert fragment in str(caught.value)
    assert "hunter2" not in str(caught.value)
