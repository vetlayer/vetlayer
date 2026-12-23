"""`scripts/registry_to_servers.py`: saved registry pages in, a servers file out.

The script makes no request of its own; every page here is invented bike-shop data.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from vetlayer import scan

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "registry_to_servers.py"
PAGES = ROOT / "tests" / "fixtures" / "registry"
OFFICIAL = "io.modelcontextprotocol.registry/official"
MARKER = "bikeshop-marker-value"


def load_script():
    spec = importlib.util.spec_from_file_location("registry_to_servers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load_script()


def meta(status="active", latest=True):
    return {OFFICIAL: {"status": status, "isLatest": latest}}


def remote(url, kind="streamable-http"):
    return {"type": kind, "url": url}


def server(name, remotes, **meta_args):
    return {"server": {"name": name, "remotes": remotes}, "_meta": meta(**meta_args)}


def page(tmp_path, entries, name="page.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"servers": entries, "metadata": {"count": len(entries)}}))
    return path


def convert(capsys, *paths):
    code = script.main([str(p) for p in paths])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def written(capsys, tmp_path, entries):
    """The entries the script writes for one page, read back through the scan loader."""
    code, out, err = convert(capsys, page(tmp_path, entries))
    assert code == 0, err
    target = tmp_path / "out.yaml"
    target.write_text(out, encoding="utf-8")
    return scan.load_servers(target)


# --- what is kept ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entry", "kept"),
    [
        (server("a/ok", [remote("https://a.example/mcp")]), True),
        (server("a/inactive", [remote("https://a.example/mcp")], status="deprecated"), False),
        (server("a/old", [remote("https://a.example/mcp")], latest=False), False),
        (server("a/sse", [remote("https://a.example/sse", kind="sse")]), False),
        (server("a/template", [remote("https://{tenant}.a.example/mcp")]), False),
        (server("a/braces", [remote("https://a.example/{x")]), False),
        (server("a/badurl", [remote("ftp://a.example/mcp")]), False),
        (server("a/nohost", [remote("https:///mcp")]), False),
        (server("a/userinfo", [remote("https://user:pw@a.example/mcp")]), False),
        (server("a/userinfo2", [remote("https://user@a.example/mcp")]), False),
        (server("a/numurl", [{"type": "streamable-http", "url": 5}]), False),
        (server("a/notype", [{"url": "https://a.example/mcp"}]), False),
        (
            server("a/typelist", [{"type": ["streamable-http"], "url": "https://a.example/mcp"}]),
            False,
        ),
        (server("a/nourl", [{"type": "streamable-http"}]), False),
        (server("a/remote-not-dict", ["https://a.example/mcp"]), False),
        ({"server": {"name": "a/nometa", "remotes": [remote("https://a.example/mcp")]}}, False),
        (
            {
                "server": {"name": "a/meta-null", "remotes": [remote("https://a.example/mcp")]},
                "_meta": None,
            },
            False,
        ),
        (
            {
                "server": {"name": "a/flags", "remotes": [remote("https://a.example/mcp")]},
                "_meta": {OFFICIAL: {"status": "active", "isLatest": "true"}},
            },
            False,
        ),
        ({"server": {"name": "a/null", "remotes": None}, "_meta": meta()}, False),
        ({"server": {"name": "a/missing"}, "_meta": meta()}, False),
        ({"server": "text", "_meta": meta()}, False),
        ({"_meta": meta()}, False),
        ("not a dict", False),
        (None, False),
        (7, False),
    ],
)
def test_the_keep_or_skip_table(entry, kept, tmp_path, capsys):
    entries = written(capsys, tmp_path, [entry])
    assert [e.url for e in entries] == (["https://a.example/mcp"] if kept else [])


def test_a_skipped_remote_is_counted_and_a_kept_one_is_not(tmp_path, capsys):
    entries = [
        server("a/one", [remote("https://a.example/mcp"), remote("https://a.example/sse", "sse")]),
        server("a/two", [remote("https://b.example/mcp")], status="deleted"),
        "junk",
    ]
    code, out, err = convert(capsys, page(tmp_path, entries))
    assert code == 0
    assert err == "1 pages, 1 entries written, 3 remotes skipped\n"


def test_a_url_with_a_host_and_port_or_path_is_kept(tmp_path, capsys):
    urls = ["https://a.example:8443/mcp", "https://b.example/mcp/", "https://c.example"]
    entries = written(capsys, tmp_path, [server("a/many", [remote(u) for u in urls])])
    assert [e.url for e in entries] == urls


# --- de-duplication and names ----------------------------------------------------------------


def test_one_entry_per_url_first_occurrence_wins_across_pages(tmp_path, capsys):
    first = page(tmp_path, [server("a/first", [remote("https://a.example/mcp")])], "p1.json")
    second = page(
        tmp_path,
        [
            server("a/second", [remote("https://a.example/mcp")]),
            server("a/c", [remote("https://c.example/m")]),
        ],
        "p2.json",
    )
    code, out, err = convert(capsys, first, second)
    assert code == 0
    target = tmp_path / "out.yaml"
    target.write_text(out)
    assert [(e.name, e.url) for e in scan.load_servers(target)] == [
        ("a/first", "https://a.example/mcp"),
        ("a/c", "https://c.example/m"),
    ]
    assert err == "2 pages, 2 entries written, 1 remotes skipped\n"


def test_a_repeated_url_inside_one_server_is_written_once(tmp_path, capsys):
    entries = written(capsys, tmp_path, [server("a/x", [remote("https://a.example/mcp")] * 2)])
    assert [e.name for e in entries] == ["a/x"]


def test_urls_that_differ_in_text_are_distinct(tmp_path, capsys):
    urls = ["https://a.example/mcp", "https://a.example/MCP", "https://a.example/mcp/x"]
    entries = written(capsys, tmp_path, [server("a/x", [remote(u) for u in urls])])
    assert [e.url for e in entries] == urls


@pytest.mark.parametrize(
    "again",
    ["HTTPS://A.Example:443/mcp", "https://a.example:443/mcp", "https://A.EXAMPLE/mcp"],
)
def test_a_url_the_scan_loader_calls_a_duplicate_is_written_once(again, tmp_path, capsys):
    remotes = [remote("https://a.example/mcp"), remote(again)]
    code, out, err = convert(capsys, page(tmp_path, [server("a/x", remotes)]))
    assert code == 0
    assert err == "1 pages, 1 entries written, 1 remotes skipped\n"
    target = tmp_path / "out.yaml"
    target.write_text(out)
    assert [e.url for e in scan.load_servers(target)] == ["https://a.example/mcp"]


# --- remotes that are not public https endpoints ----------------------------------------------

NOT_PUBLIC = [
    "http://a.example/mcp",
    "HTTP://a.example/mcp",
    "https://a.example/mcp?key=1",
    "https://a.example/mcp?",
    "https://a.example/mcp#top",
    "https://a.example/mcp#",
    "http://127.0.0.1:8080/mcp",
    "https://127.0.0.1/mcp",
    "https://127.255.255.254/mcp",
    "https://localhost/mcp",
    "https://LOCALHOST:8443/mcp",
    "https://localhost./mcp",
    "https://tools.localhost/mcp",
    "https://printer.local/mcp",
    "https://db.internal/mcp",
    "https://nas.lan/mcp",
    "https://router.home.arpa/mcp",
    "https://Router.Home.ARPA./mcp",
    "https://intranet/mcp",
    "https://10.1.2.3/mcp",
    "https://172.16.0.1/mcp",
    "https://172.31.255.1/mcp",
    "https://192.168.1.1/mcp",
    "https://100.64.0.1/mcp",
    "https://169.254.169.254/latest/meta-data",
    "https://0.0.0.0/mcp",
    "https://224.0.0.1/mcp",
    "https://240.0.0.1/mcp",
    "https://255.255.255.255/mcp",
    "https://198.51.100.7/mcp",
    "https://[::1]/mcp",
    "https://[::]/mcp",
    "https://[fe80::1]/mcp",
    "https://[fc00::1]/mcp",
    "https://[fd12:3456::1]/mcp",
    "https://[ff02::1]/mcp",
    "https://[::ffff:127.0.0.1]/mcp",
    "https://[::ffff:7f00:1]/mcp",
    "https://[::ffff:10.0.0.1]/mcp",
    "https://[::ffff:169.254.169.254]/mcp",
    "https://[2001:db8::1]/mcp",
    "https://2130706433/mcp",
    "https://0x7f000001/mcp",
    "https://0X7F000001/mcp",
    "https://017700000001/mcp",
    "https://127.1/mcp",
    "https://127.0.1/mcp",
    "https://0177.0.0.1/mcp",
    "https://0x7f.0.0.1/mcp",
    "https://0x7f.0x0.0x0.0x1/mcp",
    "https://10.1/mcp",
    "https://167772161/mcp",
    "https://127.0.0.1./mcp",
    "https://1.2.3/mcp",
    "https://1.2.3.4.5/mcp",
    "https://999.1.1.1/mcp",
    "https://08.8.8.8/mcp",
    "https://dead.beef/mcp",
]

PUBLIC = [
    "https://a.example/mcp",
    "HTTPS://A.Example:8443/mcp",
    "https://mcp.a.example",
    "https://localhost.example/mcp",
    "https://mylocal.example/mcp",
    "https://internal.example/mcp",
    "https://lan.example/mcp",
    "https://home.arpa.example/mcp",
    "https://1.2.3.4/mcp",
    "https://[2606:4700::1]/mcp",
    "https://xn--bcher-kva.example/mcp",
]


@pytest.mark.parametrize("url", NOT_PUBLIC)
def test_a_private_local_or_plain_http_remote_is_skipped_and_counted(url, tmp_path, capsys):
    entries = [server("a/x", [remote(url)])]
    code, out, err = convert(capsys, page(tmp_path, entries))
    assert code == 0
    assert err == "1 pages, 0 entries written, 1 remotes skipped\n"
    assert yaml.safe_load(out)["servers"] == []


@pytest.mark.parametrize("url", PUBLIC)
def test_a_public_https_remote_is_kept(url, tmp_path, capsys):
    assert [e.url for e in written(capsys, tmp_path, [server("a/x", [remote(url)])])] == [url]


def test_the_docstring_says_the_scan_command_itself_is_not_restricted():
    text = " ".join(script.__doc__.split())
    assert "`vetlayer scan` itself" in text and "internal servers" in text


def test_several_remotes_of_one_server_are_numbered_from_the_second(tmp_path, capsys):
    urls = [f"https://r{n}.example/mcp" for n in range(1, 4)]
    entries = written(capsys, tmp_path, [server("a/x", [remote(u) for u in urls])])
    assert [e.name for e in entries] == ["a/x", "a/x (2)", "a/x (3)"]


def test_numbering_counts_only_kept_remotes(tmp_path, capsys):
    remotes = [
        remote("https://r0.example/s", "sse"),
        remote("https://r1.example/m"),
        remote("https://r2.example/m"),
    ]
    entries = written(capsys, tmp_path, [server("a/x", remotes)])
    assert [e.name for e in entries] == ["a/x", "a/x (2)"]


@pytest.mark.parametrize("name", [None, "", "   ", "\n\t", 5, ["a"], {"a": 1}])
def test_a_missing_or_unusable_name_becomes_the_host(name, tmp_path, capsys):
    entry = {
        "server": {"name": name, "remotes": [remote("https://Shop.Example:8443/mcp")]},
        "_meta": meta(),
    }
    entries = written(capsys, tmp_path, [entry])
    assert [e.name for e in entries] == ["shop.example"]


HOSTILE = [
    "line one\nline two",
    "key: value",
    "- item",
    "# not a comment",
    "'single' and \"double\"",
    "a\r\nb\tc\x00d\x1be\x7ff\x85g\u2028h\u2029i",
    "*x",
    "&anchor value",
    "!!python/object:os.system",
    "!!binary aGk=",
    "---",
    "... end",
    "{a: b}",
    "[1, 2]",
    "? key",
    "| literal",
    "> folded",
    "%TAG ! tag:example,2026:",
    "null",
    "true",
    "123",
    "\u00e9\u4e2d\U0001f6b2 bike",
    "x" * 5000,
]


def cleaned(text):
    return script.clean_name(text)


@pytest.mark.parametrize("name", HOSTILE)
def test_hostile_names_round_trip_to_the_cleaned_name(name, tmp_path, capsys):
    entries = written(capsys, tmp_path, [server(name, [remote("https://a.example/mcp")])])
    assert len(entries) == 1
    [entry] = entries
    assert entry.name == cleaned(name)
    assert entry.name and len(entry.name) <= 100
    assert not any(ch in entry.name for ch in "\n\r\t\x00\x1b\x7f\x85\u2028\u2029")
    assert "  " not in entry.name and entry.name == entry.name.strip()


def test_cleaning_collapses_whitespace_and_control_characters():
    assert cleaned("a \n\t b\x00\x1bc  d") == "a b c d"
    assert cleaned("  edge  ") == "edge"
    assert cleaned("x" * 5000) == "x" * 100


def test_a_name_that_cleans_to_nothing_becomes_the_host(tmp_path, capsys):
    entries = written(capsys, tmp_path, [server("\x00\x01\n", [remote("https://a.example/mcp")])])
    assert [e.name for e in entries] == ["a.example"]


def test_a_numbered_name_stays_within_the_cap(tmp_path, capsys):
    remotes = [remote("https://a.example/1"), remote("https://a.example/2")]
    entries = written(capsys, tmp_path, [server("n" * 500, remotes)])
    assert [len(e.name) for e in entries] == [100, 100]
    assert entries[1].name.endswith(" (2)")


def test_the_output_is_a_mapping_with_only_servers_and_never_a_header_env(tmp_path, capsys):
    code, out, err = convert(capsys, PAGES / "page1.json")
    document = yaml.safe_load(out)
    assert set(document) == {"servers"}
    for item in document["servers"]:
        assert set(item) == {"name", "url"}
    assert "header_env" not in out


def test_the_output_starts_with_a_two_line_comment(tmp_path, capsys):
    code, out, err = convert(capsys, PAGES / "page1.json")
    lines = out.splitlines()
    assert lines[0].startswith("# ") and lines[1].startswith("# ")
    assert not lines[2].startswith("#")


def test_no_entries_still_loads(tmp_path, capsys):
    entries = written(capsys, tmp_path, [])
    assert entries == []


# --- the fixture pages ---------------------------------------------------------------------


def test_the_fixture_pages_give_the_expected_servers_file(tmp_path, capsys):
    code, out, err = convert(capsys, PAGES / "page1.json", PAGES / "page2.json")
    assert code == 0
    target = tmp_path / "servers.yaml"
    target.write_text(out, encoding="utf-8")
    entries = scan.load_servers(target)
    assert [(e.name, e.url) for e in entries] == [
        ("example.bikeshop/workshop", "https://mcp.bikeshop.example/mcp"),
        ("example.bikeshop/workshop (2)", "https://staff.bikeshop.example/mcp"),
        ("example.bikeshop/parts", "https://parts.bikeshop.example/mcp"),
    ]
    assert all(e.header_env is None for e in entries)
    assert err == "2 pages, 3 entries written, 5 remotes skipped\n"


def test_the_summary_line_has_counts_only(tmp_path, capsys):
    code, out, err = convert(capsys, PAGES / "page1.json", PAGES / "page2.json")
    assert err.count("\n") == 1
    assert "bikeshop" not in err and "example" not in err


# --- errors ----------------------------------------------------------------------------------


def bad_pages(tmp_path):
    undecodable = tmp_path / "bytes.json"
    undecodable.write_bytes(b"\xff\xfe" + MARKER.encode())
    garbage = tmp_path / "garbage.json"
    garbage.write_text(f"{{ {MARKER}")
    return {
        "missing": tmp_path / f"{MARKER}-missing.json",
        "garbage": garbage,
        "undecodable": undecodable,
        "directory": tmp_path,
        "list": _write(tmp_path / "list.json", [MARKER]),
        "no servers": _write(tmp_path / "none.json", {"metadata": MARKER}),
        "servers not list": _write(tmp_path / "dict.json", {"servers": {MARKER: 1}}),
        "string": _write(tmp_path / "string.json", MARKER),
        "deep": _write_text(tmp_path / "deep.json", "[" * 100000 + "]" * 100000),
    }


def _write(path, document):
    path.write_text(json.dumps(document))
    return path


def _write_text(path, text):
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "garbage",
        "undecodable",
        "directory",
        "list",
        "no servers",
        "servers not list",
        "string",
        "deep",
    ],
)
def test_an_unusable_page_is_exit_2_naming_the_position_only(case, tmp_path, capsys):
    bad = bad_pages(tmp_path)[case]
    good = PAGES / "page1.json"
    code, out, err = convert(capsys, good, bad)
    assert code == 2
    assert out == ""
    assert err.count("\n") == 1
    assert "argument 2" in err
    assert MARKER not in err and str(tmp_path) not in err and "json" not in err


def test_the_first_unusable_page_is_the_one_named(tmp_path, capsys):
    bad = bad_pages(tmp_path)
    code, out, err = convert(capsys, bad["garbage"], bad["missing"])
    assert code == 2 and "argument 1" in err


def test_no_arguments_is_exit_2_with_a_usage_line(capsys):
    code, out, err = convert(capsys)
    assert code == 2
    assert out == "" and err.count("\n") == 1 and "PAGE.json" in err


# --- the script as a process -----------------------------------------------------------------


def test_the_script_file_runs_as_a_process(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(PAGES / "page1.json"), str(PAGES / "page2.json")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == "2 pages, 3 entries written, 5 remotes skipped\n"
    target = tmp_path / "servers.yaml"
    target.write_text(result.stdout, encoding="utf-8")
    assert len(scan.load_servers(target)) == 3


def test_the_process_exits_2_on_a_missing_file(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(tmp_path / "nowhere.json")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "nowhere" not in result.stderr


def test_the_script_opens_no_network_connection():
    source = SCRIPT.read_text()
    for word in ("socket", "httpx", "urllib.request", "http.client", "requests", "subprocess"):
        assert word not in source
