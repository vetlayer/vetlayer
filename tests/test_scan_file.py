"""The servers file and the directory names of `scan`: every refusal, and no echo of a value."""

import re
from pathlib import Path

import pytest

from vetlayer.scan import Entry, ScanFileError, directory_names, load_servers

# A value someone may have pasted where it does not belong: it must never come back in a message.
MARKER = "pastedmark-8821"
# A good entry, left open for one more key.
GOOD = "- name: a\n    url: https://a.example/mcp\n    "

pytestmark = pytest.mark.usefixtures("no_outside_lookup")


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "servers.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def two(first: str, second: str) -> str:
    return f"servers:\n  - {{name: a, url: '{first}'}}\n  - {{name: b, url: '{second}'}}\n"


def refused(tmp_path: Path, text: str) -> str:
    with pytest.raises(ScanFileError) as caught:
        load_servers(write(tmp_path, text))
    message = str(caught.value)
    assert MARKER not in message
    assert "\n" not in message
    return message


# --- what a good file gives ------------------------------------------------------------------


def test_a_good_file_gives_its_entries_in_order(tmp_path):
    entries = load_servers(
        write(
            tmp_path,
            """
servers:
  - name: Bike shop
    url: https://mcp.bikeshop.example/mcp
  - name: Bike shop, staff
    url: https://staff.bikeshop.example/mcp
    header_env: BIKESHOP_TOKEN
""",
        )
    )
    assert entries == [
        Entry(1, "Bike shop", "https://mcp.bikeshop.example/mcp", None),
        Entry(2, "Bike shop, staff", "https://staff.bikeshop.example/mcp", "BIKESHOP_TOKEN"),
    ]


def test_an_empty_servers_list_is_valid(tmp_path):
    assert load_servers(write(tmp_path, "servers: []\n")) == []


@pytest.mark.parametrize("name", ["_X", "a1", "BIKESHOP_TOKEN", "_", "x_9"])
def test_header_env_accepts_variable_names(tmp_path, name):
    text = f"servers:\n  - name: a\n    url: https://a.example/mcp\n    header_env: {name}\n"
    assert load_servers(write(tmp_path, text))[0].header_env == name


# --- what a bad file gives ---------------------------------------------------------------------


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(ScanFileError) as caught:
        load_servers(tmp_path / f"{MARKER}.yaml")
    assert MARKER not in str(caught.value)
    assert "servers" in str(caught.value)


def test_a_directory_is_refused(tmp_path):
    with pytest.raises(ScanFileError):
        load_servers(tmp_path)


def test_a_file_that_is_not_utf8_is_refused(tmp_path):
    path = tmp_path / "servers.yaml"
    path.write_bytes(b"servers: [\xff\xfe]")
    with pytest.raises(ScanFileError):
        load_servers(path)


@pytest.mark.parametrize(
    "text",
    [
        f"servers: [{MARKER}\n",
        f"{MARKER}: [: :\n  - x",
        "servers:\n\t- name: a\n",
        f"servers: &a\n  - *{MARKER}\n",
    ],
)
def test_text_that_is_not_yaml_is_refused(tmp_path, text):
    assert "YAML" in refused(tmp_path, text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "# only a comment\n",
        f"{MARKER}\n",
        f"- {MARKER}\n",
        "servers:\n",
        f"servers: {MARKER}\n",
        f"servers: {{name: {MARKER}}}\n",
        "servers: 7\n",
        f"{MARKER}: []\n",
        f"servers: []\n{MARKER}: x\n",
        f"servers: []\ntoken: {MARKER}\n",
    ],
)
def test_the_wrong_overall_shape_is_refused(tmp_path, text):
    message = refused(tmp_path, text)
    assert "servers" in message


@pytest.mark.parametrize(
    ("entry", "number", "key"),
    [
        (f"- {MARKER}", 1, None),
        ("- [1, 2]", 1, None),
        ("- null", 1, None),
        (GOOD + f"{MARKER}: x", 1, None),
        (GOOD + f"token: {MARKER}", 1, None),
        (GOOD + f"header: Bearer {MARKER}", 1, None),
        ("- url: https://a.example/mcp", 1, "name"),
        ("- name: ''\n    url: https://a.example/mcp", 1, "name"),
        ("- name: '   '\n    url: https://a.example/mcp", 1, "name"),
        ("- name: 12\n    url: https://a.example/mcp", 1, "name"),
        ("- name: [a]\n    url: https://a.example/mcp", 1, "name"),
        ("- name: yes\n    url: https://a.example/mcp", 1, "name"),
        ("- name: a", 1, "url"),
        ("- name: a\n    url: 12", 1, "url"),
        ("- name: a\n    url: [x]", 1, "url"),
        (f"- name: a\n    url: ftp://{MARKER}.example/mcp", 1, "url"),
        (f"- name: a\n    url: https://u:{MARKER}@/mcp", 1, "url"),
        (f"- name: a\n    url: 'https://a.example/{MARKER} x'", 1, "url"),
        (f"- name: a\n    url: https://a.example:{MARKER}/mcp", 1, "url"),
        (f"- name: a\n    url: {MARKER}", 1, "url"),
        ("- name: a\n    url: ''", 1, "url"),
        (GOOD + "header_env: ''", 1, "header_env"),
        (GOOD + "header_env: 9X", 1, "header_env"),
        (GOOD + f"header_env: 'Bearer {MARKER}'", 1, "header_env"),
        (GOOD + f"header_env: 'A-{MARKER}'", 1, "header_env"),
        (GOOD + f"header_env: '{MARKER}=1'", 1, "header_env"),
        (GOOD + f'header_env: "{MARKER}\\n"', 1, "header_env"),
        (GOOD + f"header_env: 'é{MARKER}'", 1, "header_env"),
        (GOOD + "header_env: 12", 1, "header_env"),
        (GOOD + "header_env: [A]", 1, "header_env"),
        (GOOD + "header_env: null", 1, "header_env"),
    ],
)
def test_a_bad_entry_is_named_by_number_and_key(tmp_path, entry, number, key):
    message = refused(tmp_path, f"servers:\n  {entry}\n")
    assert f"Entry {number}" in message
    if key:
        assert f"`{key}`" in message


def test_the_entry_number_counts_from_one_in_file_order(tmp_path):
    good = "  - name: a{n}\n    url: https://a{n}.example/mcp\n"
    text = "servers:\n" + "".join(good.format(n=n) for n in range(6))
    text += f"  - name: bad\n    url: ftp://{MARKER}\n"
    message = refused(tmp_path, text)
    assert "Entry 7" in message and "`url`" in message


def test_a_bad_url_in_a_late_entry_refuses_the_whole_file(tmp_path):
    # Nothing is scanned: the check runs before any request, so a recording server sees none.
    from url_servers import stub_server

    with stub_server("401") as stub:
        text = f"servers:\n  - name: a\n    url: {stub.origin}/mcp\n  - name: b\n    url: nope\n"
        refused(tmp_path, text)
        assert stub.requests == []


def test_duplicate_urls_are_a_file_error_naming_both_entries(tmp_path):
    text = (
        "servers:\n"
        "  - {name: a, url: 'https://a.example/mcp'}\n"
        "  - {name: b, url: 'https://b.example/mcp'}\n"
        "  - {name: c, url: 'https://a.example/mcp'}\n"
    )
    message = refused(tmp_path, text)
    assert "Entries 1 and 3 have the same" in message
    assert "a.example" not in message


@pytest.mark.parametrize(
    "url",
    [
        f"https://user:{MARKER}@a.example/mcp",
        f"https://{MARKER}@a.example/mcp",
        "https://:@a.example/mcp",
        f"https://a.example/mcp?api_key={MARKER}",
        "https://a.example/mcp?",
        f"https://a.example/mcp#{MARKER}",
        "https://a.example/mcp#",
        f"https://a.example?{MARKER}",
    ],
)
def test_a_url_here_cannot_carry_userinfo_a_query_or_a_fragment(tmp_path, url):
    good = "  - {name: ok, url: 'https://ok.example/mcp'}\n"
    message = refused(tmp_path, f"servers:\n{good}  - {{name: b, url: '{url}'}}\n")
    assert message == "Entry 2: a URL here has no userinfo, query or fragment."


@pytest.mark.parametrize(
    "second",
    [
        "HTTPS://A.Example:443/mcp",
        "https://a.example:443/mcp",
        "https://A.EXAMPLE/mcp",
        "HTTPS://a.example/mcp",
    ],
)
def test_duplicates_are_found_after_normalising_scheme_host_and_default_port(tmp_path, second):
    text = two("https://a.example/mcp", second)
    message = refused(tmp_path, text)
    assert "Entries 1 and 2" in message


def test_default_http_port_and_an_empty_path_also_match(tmp_path):
    text = "servers:\n  - {name: a, url: 'http://a.example'}\n  - {name: b, url: 'HTTP://A.example:80/'}\n"
    assert "Entries 1 and 2" in refused(tmp_path, text)


@pytest.mark.parametrize(
    "second",
    ["https://a.example/MCP", "https://a.example:8443/mcp", "http://a.example/mcp"],
)
def test_urls_that_differ_in_path_case_port_or_scheme_are_not_duplicates(tmp_path, second):
    text = two("https://a.example/mcp", second)
    assert [entry.url for entry in load_servers(write(tmp_path, text))][1] == second


def test_the_url_is_kept_as_written(tmp_path):
    text = "servers:\n  - {name: a, url: 'HTTPS://A.Example:443/mcp'}\n"
    assert load_servers(write(tmp_path, text))[0].url == "HTTPS://A.Example:443/mcp"


def test_messages_never_echo_names_urls_or_values(tmp_path):
    # Every refusal above already searches its message for MARKER; this one puts the marker in
    # a name and a url that are themselves fine, next to the error.
    text = (
        f"servers:\n  - name: {MARKER}\n    url: https://{MARKER}.example/mcp\n"
        f"  - name: {MARKER}2\n    url: https://{MARKER}.example/mcp\n"
    )
    message = refused(tmp_path, text)
    assert "Entr" in message


# --- directory names ----------------------------------------------------------------------------

SAFE = re.compile(r"[a-z0-9._-]{1,100}")


def names(*urls: str) -> list[str]:
    return directory_names(list(urls))


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://mcp.bikeshop.example/mcp", "mcp.bikeshop.example"),
        ("https://MCP.BikeShop.EXAMPLE/mcp", "mcp.bikeshop.example"),
        ("http://127.0.0.1:8080/mcp", "127.0.0.1_8080"),
        ("https://bikeshop.example:443/mcp", "bikeshop.example_443"),
        ("https://bikeshop.example/mcp", "bikeshop.example"),
        ("https://user:pw@bikeshop.example/mcp", "bikeshop.example"),
        ("https://[::1]:9000/mcp", "__1_9000"),
        ("https://[2001:db8::7]/mcp", "2001_db8__7"),
        ("https://b\u00fccher.example/mcp", "b_cher.example"),
    ],
)
def test_one_server_per_host_is_named_by_its_host_and_port(url, expected):
    assert names(url) == [expected]


@pytest.mark.parametrize(
    "url",
    [
        "https://../x",
        "https://./x",
        "https://.hidden.example/x",
        "https://%2e%2e/x",
        "https://%2e%2e%2f%2e%2e/x",
        "https://a%2fb.example/x",
        "https://a\\b.example/x",
        "https://u:p@../x",
        "https://[::1]/x",
        "https://" + "a" * 300 + ".example/mcp",
        "https://" + "a." * 200 + "example/mcp",
        "https://\u202e.example/mcp",
        "https://\u4e2d\u6587.example/mcp",
        "https://host.example./mcp",
        "https://con.example/mcp",
        "https://...../mcp",
        "https://-.example/mcp",
    ],
)
def test_a_directory_name_is_one_safe_path_component_whatever_the_url_says(url):
    [name] = names(url)
    assert SAFE.fullmatch(name), name
    assert name not in (".", "..")
    assert not name.startswith(".")
    assert "/" not in name and "\\" not in name


def test_userinfo_never_reaches_a_directory_name():
    assert "secret" not in names("https://user:secret@bikeshop.example/mcp")[0]


def test_a_very_long_host_is_capped():
    [name] = names("https://" + "a" * 300 + ".example/mcp")
    assert len(name) == 100


def test_same_host_with_two_paths_is_told_apart_by_path():
    assert names("https://bikeshop.example/mcp", "https://bikeshop.example/staff/mcp") == [
        "bikeshop.example_mcp",
        "bikeshop.example_staff_mcp",
    ]


def test_a_colliding_host_leaves_a_unique_host_alone():
    assert names(
        "https://bikeshop.example/a", "https://other.example/a", "https://bikeshop.example/b"
    ) == ["bikeshop.example_a", "other.example", "bikeshop.example_b"]


def test_same_host_and_path_with_different_queries_get_numeric_suffixes_in_file_order():
    assert names(
        "https://bikeshop.example/mcp?tenant=a",
        "https://bikeshop.example/mcp?tenant=b",
        "https://bikeshop.example/mcp?tenant=c",
    ) == ["bikeshop.example_mcp_1", "bikeshop.example_mcp_2", "bikeshop.example_mcp_3"]


def test_paths_that_differ_only_in_case_get_names_that_differ_by_more_than_case():
    out = names("https://bikeshop.example/Foo", "https://bikeshop.example/foo")
    assert out == ["bikeshop.example_foo_1", "bikeshop.example_foo_2"]
    assert len({name.lower() for name in out}) == 2


def test_every_name_is_lower_case_and_unique_ignoring_case():
    out = names(
        "https://Bikeshop.Example/Foo",
        "https://bikeshop.example/FOO",
        "https://bikeshop.example/foo",
        "https://BIKESHOP.example:8443/Foo",
        "https://bikeshop.example:8443/foo",
        "https://bikeshop.example/foo?A=1",
    )
    assert all(name == name.lower() for name in out)
    assert len({name.lower() for name in out}) == len(out)


def test_a_root_path_still_gets_a_name():
    out = names("https://bikeshop.example/", "https://bikeshop.example")
    assert len(set(out)) == 2
    assert all(SAFE.fullmatch(n) for n in out)


def test_names_are_unique_even_when_a_suffix_meets_another_name():
    out = names(
        "https://bikeshop.example/a",
        "https://bikeshop.example/a?x=1",
        "https://bikeshop.example/a_1",
    )
    assert len(set(out)) == 3
    assert all(SAFE.fullmatch(n) for n in out)


def test_the_mapping_depends_only_on_the_file():
    urls = [
        "https://a.example/x",
        "https://a.example/y",
        "https://b.example/x?q=1",
        "https://b.example/x?q=2",
    ]
    assert directory_names(urls) == directory_names(list(urls))
    assert directory_names(urls[:2])[0] == directory_names(urls)[0]


def test_two_hosts_that_sanitise_alike_do_not_collide():
    out = names("https://b\u00fccher.example/mcp", "https://b\u00e4cher.example/mcp")
    assert len(set(out)) == 2


def test_long_colliding_names_stay_within_the_cap():
    host = "a" * 300 + ".example"
    out = names(f"https://{host}/one", f"https://{host}/two")
    assert len(set(out)) == 2
    assert all(SAFE.fullmatch(n) for n in out)
