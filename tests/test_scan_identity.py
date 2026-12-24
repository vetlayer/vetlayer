"""Two spellings that the HTTP client sends to the same place name one server."""

from functools import partial
from pathlib import Path

import anyio
import pytest

from vetlayer import scan as scan_module
from vetlayer.scan import Entry, ScanFileError, scan_servers, server_key

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

SAME = [
    ("https://b\u00fccher.example/mcp", "https://xn--bcher-kva.example/mcp"),
    ("https://api\u3002shop.example/mcp", "https://api.shop.example/mcp"),
    ("https://shop.example/a/../mcp", "https://shop.example/mcp"),
    ("https://Shop.example/mcp", "https://shop.example/mcp"),
    ("https://shop.example:443/mcp", "https://shop.example/mcp"),
    ("http://shop.example:80/mcp", "http://shop.example/mcp"),
    ("https://shop.example", "https://shop.example/"),
]
DIFFERENT = [
    ("https://shop.example/a", "https://shop.example/b"),
    ("https://shop.example/mcp", "https://shop.example:8443/mcp"),
    ("https://shop.example/mcp", "http://shop.example/mcp"),
    ("https://shop.example/mcp", "https://shop.example/mcp/"),
    ("https://shop.example/Mcp", "https://shop.example/mcp"),
    ("https://shop.example/mcp", "https://shop2.example/mcp"),
]


def write(path: Path, first: str, second: str) -> Path:
    path.write_text(
        f'servers:\n  - {{name: A, url: "{first}"}}\n  - {{name: B, url: "{second}"}}\n',
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(("first", "second"), SAME)
def test_two_spellings_of_one_server_are_refused_in_one_file(first, second, tmp_path):
    with pytest.raises(ScanFileError, match="have the same `url`"):
        scan_module.load_servers(write(tmp_path / "s.yaml", first, second))


@pytest.mark.parametrize(("first", "second"), DIFFERENT)
def test_different_servers_are_accepted_in_one_file(first, second, tmp_path):
    assert len(scan_module.load_servers(write(tmp_path / "s.yaml", first, second))) == 2


@pytest.mark.parametrize(("first", "second"), SAME)
def test_the_same_key_for_every_spelling(first, second):
    assert server_key(first) == server_key(second)


@pytest.mark.parametrize(("first", "second"), SAME)
def test_one_server_under_two_spellings_is_skipped_on_resume(first, second, tmp_path):
    calls = []

    async def reader(entry):
        calls.append(entry.url)
        return scan_module.Outcome("error", message="x", kind="error")

    def go(url, resume):
        return anyio.run(
            partial(
                scan_servers,
                [Entry(1, "S", url)],
                Path(tmp_path),
                environ={},
                lint_entry=reader,
                resume=resume,
            )
        )

    go(first, False)
    assert go(second, True) == []
    assert calls == [first]


def test_a_url_the_client_cannot_read_keeps_the_plain_reading():
    assert server_key("http://0177.0.0.1/mcp") == ("http", "0177.0.0.1", None, "/mcp")
