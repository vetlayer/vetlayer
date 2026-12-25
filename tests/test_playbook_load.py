"""`load_playbook`: the file's shape, and a fixed sentence for every way it can be refused."""

import os
import subprocess
import sys

import pytest

from vetlayer.playbook import (
    MAX_BYTES,
    PLAYBOOK_ERRORS,
    Playbook,
    PlaybookError,
    load_playbook,
)

MARK = "plantedmark4471"
GOOD = "---\nname: triage\ndescription: Look at a ticket.\ntools:\n  - get_tickets\n---\nBody.\n"


def write(tmp_path, content, name="p.md"):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


def refused(path):
    with pytest.raises(PlaybookError) as caught:
        load_playbook(path)
    return caught.value


def test_a_playbook_is_read_with_its_fields_and_its_body(tmp_path):
    got = load_playbook(write(tmp_path, GOOD))
    assert got == Playbook("triage", "Look at a ticket.", ("get_tickets",), "Body.\n")


def test_name_and_description_are_optional(tmp_path):
    got = load_playbook(write(tmp_path, "---\ntools: [a]\n---\n"))
    assert got == Playbook(None, None, ("a",), "")


def test_the_list_keeps_its_order_and_its_repeats(tmp_path):
    got = load_playbook(write(tmp_path, "---\ntools: [b, a, b]\n---\n"))
    assert got.tools == ("b", "a", "b")


def test_crlf_line_ends_are_accepted(tmp_path):
    got = load_playbook(write(tmp_path, "---\r\ntools: [a]\r\n---\r\nbody\r\n"))
    assert got.tools == ("a",) and got.body == "body\r\n"


def test_a_symlink_to_a_regular_file_is_followed(tmp_path):
    real = write(tmp_path, GOOD)
    link = tmp_path / "link.md"
    link.symlink_to(real)
    assert load_playbook(link).name == "triage"


def test_every_sentence_starts_with_the_command_and_has_a_key_of_its_own():
    assert set(PLAYBOOK_ERRORS) == {
        "not_a_file",
        "too_large",
        "not_text",
        "no_front_matter",
        "front_matter_unreadable",
        "unknown_key",
        "tools_not_strings",
        "name_not_text",
        "description_not_text",
    }
    assert all(text.startswith("vetlayer playbook: ") for text in PLAYBOOK_ERRORS.values())
    assert len(set(PLAYBOOK_ERRORS.values())) == len(PLAYBOOK_ERRORS)


def test_the_error_carries_its_key_and_prints_its_sentence():
    error = PlaybookError("unknown_key")
    assert error.key == "unknown_key"
    assert str(error) == PLAYBOOK_ERRORS["unknown_key"]


def test_a_missing_path_is_not_a_file(tmp_path):
    assert refused(tmp_path / "nope.md").key == "not_a_file"


def test_a_directory_is_not_a_file(tmp_path):
    assert refused(tmp_path).key == "not_a_file"


def test_a_path_with_a_nul_is_not_a_file(tmp_path):
    assert refused(str(tmp_path / "a\0b")).key == "not_a_file"


def test_a_dangling_symlink_is_not_a_file(tmp_path):
    link = tmp_path / "dangling.md"
    link.symlink_to(tmp_path / "gone.md")
    assert refused(link).key == "not_a_file"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_fifo_without_a_writer_is_refused_and_does_not_hang(tmp_path):
    fifo = tmp_path / "pipe.md"
    os.mkfifo(fifo)
    code = (
        "import sys\n"
        "from vetlayer.playbook import load_playbook, PlaybookError\n"
        "try:\n    load_playbook(sys.argv[1])\n"
        "except PlaybookError as e:\n    print(e.key)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(fifo)], capture_output=True, text=True, timeout=30
    )
    assert done.stdout.strip() == "not_a_file"


def test_a_file_of_exactly_the_limit_is_accepted_and_one_more_byte_is_refused(tmp_path):
    head = "---\ntools: [a]\n---\n"
    exact = head + "x" * (MAX_BYTES - len(head))
    assert MAX_BYTES == 256 * 1024
    assert load_playbook(write(tmp_path, exact, "exact.md")).tools == ("a",)
    assert refused(write(tmp_path, exact + "x", "over.md")).key == "too_large"


def test_a_file_that_is_not_utf8_is_not_text(tmp_path):
    assert refused(write(tmp_path, b"---\ntools: [a]\n---\n\xff\xfe")).key == "not_text"


def test_a_byte_order_mark_means_no_front_matter(tmp_path):
    assert refused(write(tmp_path, b"\xef\xbb\xbf" + GOOD.encode())).key == "no_front_matter"


@pytest.mark.parametrize(
    "content",
    [
        "",
        "Just text.\n",
        "\n---\ntools: [a]\n---\n",
        " ---\ntools: [a]\n---\n",
        "--- \ntools: [a]\n---\n",
        "----\ntools: [a]\n---\n",
        "---\ntools: [a]\n",
        "---\ntools: [a]\n--- \nbody",
        "---",
    ],
)
def test_no_front_matter_without_an_opening_and_a_closing_line(tmp_path, content):
    assert refused(write(tmp_path, content)).key == "no_front_matter"


@pytest.mark.parametrize(
    "front",
    [
        "tools: [a\n",
        "tools: [a]\n  bad: indent\n",
        "- a\n- b\n",
        "just a string\n",
        "42\n",
        "tools: !!python/object/apply:os.getcwd []\n",
        "tools: !!python/object:os.PathLike {}\n",
        "!!python/name:os.system\n",
        "d: 2024-13-45\n",
        "[" * 100000 + "\n",
    ],
)
def test_front_matter_that_yaml_cannot_read_or_that_is_no_mapping_is_unreadable(tmp_path, front):
    assert refused(write(tmp_path, f"---\n{front}---\n")).key == "front_matter_unreadable"


def test_a_yaml_memory_error_is_unreadable(tmp_path, monkeypatch):
    def boom(_text):
        raise MemoryError

    monkeypatch.setattr("vetlayer.playbook.yaml.safe_load", boom)
    assert refused(write(tmp_path, GOOD)).key == "front_matter_unreadable"


def test_only_safe_load_reads_the_front_matter(tmp_path, monkeypatch):
    seen = []

    def spy(text):
        seen.append(text)
        return {"tools": ["a"]}

    monkeypatch.setattr("vetlayer.playbook.yaml.safe_load", spy)
    load_playbook(write(tmp_path, "---\nx\n---\nafter\n"))
    assert seen == ["x"]


@pytest.mark.parametrize(
    "front", ["tools: [a]\nowner: me\n", "tools: [a]\nTools: [b]\n", "tools: [a]\n1: x\n"]
)
def test_a_key_outside_the_three_is_refused(tmp_path, front):
    assert refused(write(tmp_path, f"---\n{front}---\n")).key == "unknown_key"


@pytest.mark.parametrize(
    "front",
    [
        "",
        "name: x\n",
        "tools: get_tickets\n",
        "tools: {a: b}\n",
        "tools: [a, 3]\n",
        "tools: [a, null]\n",
        "tools: [a, [b]]\n",
        "tools: [a, '']\n",
        "tools: []\n",
        "tools:\n",
    ],
)
def test_tools_must_be_a_non_empty_list_of_non_empty_strings(tmp_path, front):
    assert refused(write(tmp_path, f"---\n{front}---\n")).key == "tools_not_strings"


@pytest.mark.parametrize("value", ["3", "[a]", "{a: b}", "null", "true"])
def test_name_and_description_must_be_strings_when_present(tmp_path, value):
    assert refused(write(tmp_path, f"---\nname: {value}\ntools: [a]\n---\n")).key == "name_not_text"
    got = refused(write(tmp_path, f"---\ndescription: {value}\ntools: [a]\n---\n"))
    assert got.key == "description_not_text"


@pytest.mark.parametrize(
    "setup",
    [
        lambda tmp: tmp / "gone" / MARK,
        lambda tmp: write(tmp, f"---\ntools: [a]\nk{MARK}: 1\n---\n"),
        lambda tmp: write(tmp, f"---\ntools: {MARK}\n---\n"),
        lambda tmp: write(tmp, f"---\ntools: [a\n{MARK}\n---\n"),
        lambda tmp: write(tmp, f"---\ntools: !!python/object:{MARK} {{}}\n---\n"),
        lambda tmp: write(tmp, f"---\nname: [{MARK}]\ntools: [a]\n---\n"),
        lambda tmp: write(tmp, f"{MARK}\n"),
        lambda tmp: write(tmp, MARK.encode() + b"\xff"),
    ],
)
def test_no_sentence_holds_text_of_the_file_the_path_or_an_exception(tmp_path, setup):
    target = setup(tmp_path)
    got = refused(target)
    assert MARK not in str(got) and str(got) in PLAYBOOK_ERRORS.values()
    assert got.__cause__ is None and got.__suppress_context__
