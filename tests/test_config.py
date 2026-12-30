"""The proxy's config file: defaults, strictness, and refusals that never repeat the file."""

import json
import os
import stat
import threading
import time
from pathlib import Path

import pytest

from vetlayer.config import (
    CONFIG_ERRORS,
    DEFAULT_MAX_TOTAL_BYTES,
    Config,
    ConfigError,
    load_config,
)
from vetlayer.record import Allowlist

SECRET = "zq-planted-word-7"
MIB = 1024 * 1024
PREFIX = "vetlayer proxy: "
KEEP_FORM = "is not of the form <tool>:args.<key>, <tool>:result.<key> or <tool>:error.message."

SENTENCES = {
    "unreadable": PREFIX + "config.toml cannot be read.",
    "not_regular": PREFIX + "config.toml is not a regular file.",
    "too_large": PREFIX + "config.toml is over 64 KiB.",
    "not_utf8": PREFIX + "config.toml is not valid UTF-8.",
    "bad_toml": PREFIX + "config.toml is not valid TOML.",
    "unknown_table": PREFIX
    + "config.toml has a table or key that is not known; the tables are [record] and [guard].",
    "upstream_table": PREFIX
    + "config.toml: the upstream command is given with --stdio; [upstream] is not a table of "
    "this file.",
    "record_not_table": PREFIX + "config.toml: record must be a table.",
    "unknown_record_key": PREFIX
    + "config.toml: [record] has a key that is not known; the keys are keep, "
    "max_file_mb and max_total_mb.",
    "keep_type": PREFIX + "config.toml: [record] keep must be an array of strings.",
    "keep_many": PREFIX + "config.toml: [record] keep holds more than 1000 entries.",
    "keep_entry": PREFIX + "config.toml: [record] keep entry {0} " + KEEP_FORM,
    "max_file_mb": PREFIX
    + "config.toml: [record] max_file_mb must be a whole number from 1 to 1024.",
    "max_total_mb": PREFIX
    + "config.toml: [record] max_total_mb must be a whole number from 1 to 1048576.",
    "max_total_mb_stdio": PREFIX
    + "config.toml: [record] max_total_mb works over HTTP only, not yet with --stdio; nothing "
    "was started.",
    "require_recording_stdio": PREFIX
    + "config.toml: [guard] require_recording works over HTTP only, not yet with --stdio; nothing "
    "was started.",
}


def put(tmp_path: Path, text: str | bytes) -> Path:
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir(exist_ok=True)
    data = text if isinstance(text, bytes) else text.encode()
    (directory / "config.toml").write_bytes(data)
    return directory


def refusal(directory: Path) -> ConfigError:
    with pytest.raises(ConfigError) as caught:
        load_config(directory)
    return caught.value


def test_the_table_of_sentences_is_the_one_in_these_tests():
    assert set(CONFIG_ERRORS) == set(SENTENCES)
    for key, sentence in SENTENCES.items():
        assert CONFIG_ERRORS[key] == sentence


# Refusals first

UPSTREAM_SHAPES = [
    '[upstream]\ncommand = "python server.py"\n',
    "[upstream]\n",
    "[upstream]\ncommand = 5\n",
    '[upstream]\ncommand = ""\n',
    f'[upstream]\ncommand = "TOKEN={SECRET} python server.py"\n',
    f'[upstream]\n{SECRET} = "x"\n',
    f'upstream = "{SECRET}"\n',
    f"upstream = [1, 2, '{SECRET}']\n",
    f'[[upstream]]\ncommand = "{SECRET}"\n',
    f'[record]\nmax_file_mb = 8\n[upstream]\ncommand = "{SECRET}"\n',
    f'[upstream]\ncommand = "ok"\n[{SECRET}]\n',
]

REFUSED = [
    *[(text, "upstream_table") for text in UPSTREAM_SHAPES],
    (f"[{SECRET}]\nx = 1\n", "unknown_table"),
    (f"[record]\n[{SECRET}]\n", "unknown_table"),
    (f"{SECRET} = 1\n", "unknown_table"),
    (f'[record]\n{SECRET} = "x"\n', "unknown_record_key"),
    (f'record = "{SECRET}"\n', "record_not_table"),
    (f'[[record]]\nkeep = ["{SECRET}"]\n', "record_not_table"),
    (f'[record]\nkeep = "{SECRET}"\n', "keep_type"),
    ("[record]\nkeep = [1]\n", "keep_type"),
    (f'[record]\nkeep = [["{SECRET}"]]\n', "keep_type"),
    (f'[record]\nkeep = {{ a = "{SECRET}" }}\n', "keep_type"),
    ("[record]\nmax_file_mb = true\n", "max_file_mb"),
    ("[record]\nmax_file_mb = 64.0\n", "max_file_mb"),
    ("[record]\nmax_file_mb = 0\n", "max_file_mb"),
    ("[record]\nmax_file_mb = -1\n", "max_file_mb"),
    ("[record]\nmax_file_mb = 1025\n", "max_file_mb"),
    (f'[record]\nmax_file_mb = "{SECRET}"\n', "max_file_mb"),
    ("[record]\nmax_file_mb = 2000-01-01\n", "max_file_mb"),
    ("[record]\nmax_file_mb = [64]\n", "max_file_mb"),
    (f"[record]\nmax_file_mb = 1\nmax_file_mb = 2\n# {SECRET}\n", "bad_toml"),
    ("[record]\nmax_total_mb = true\n", "max_total_mb"),
    ("[record]\nmax_total_mb = 64.0\n", "max_total_mb"),
    ("[record]\nmax_total_mb = 0\n", "max_total_mb"),
    ("[record]\nmax_total_mb = -1\n", "max_total_mb"),
    ("[record]\nmax_total_mb = 1048577\n", "max_total_mb"),
    (f'[record]\nmax_total_mb = "{SECRET}"\n', "max_total_mb"),
    ("[record]\nmax_total_mb = 2000-01-01\n", "max_total_mb"),
    ("[record]\nmax_total_mb = [64]\n", "max_total_mb"),
    ("max_total_mb = 64\n", "unknown_table"),
    (f"[record]\nmax_total_gb = 1\n# {SECRET}\n", "unknown_record_key"),
    (f"[upstream\ncommand = '{SECRET}'\n", "bad_toml"),
    (f"this is not toml {SECRET}\n", "bad_toml"),
    ("a = " + "[" * 30000 + "\n", "bad_toml"),
]


@pytest.mark.parametrize(("text", "key"), REFUSED)
def test_a_file_that_is_not_in_the_format_is_refused_with_its_fixed_sentence(tmp_path, text, key):
    directory = put(tmp_path, text)
    error = refusal(directory)
    assert error.key == key
    assert str(error) == SENTENCES[key]
    assert SECRET not in str(error) and SECRET not in repr(error)


@pytest.mark.parametrize(
    ("text", "position"),
    [
        (f'[record]\nkeep = ["list_products:args.status", "{SECRET}"]\n', 1),
        (f'[record]\nkeep = ["list_products:args"]\n# {SECRET}\n', 0),
        (f'[record]\nkeep = ["list_products:{SECRET}.status"]\n', 0),
    ],
)
def test_a_keep_entry_the_allowlist_refuses_is_refused_without_its_text(tmp_path, text, position):
    error = refusal(put(tmp_path, text))
    assert error.key == "keep_entry"
    assert str(error) == SENTENCES["keep_entry"].format(position)
    assert SECRET not in str(error)


def test_a_bad_keep_entry_is_named_by_its_position_from_zero(tmp_path):
    for entries, position in (('"bad"', 0), ('"*:args.a", "*:args.b", "bad"', 2)):
        error = refusal(put(tmp_path, f"[record]\nkeep = [{entries}]\n"))
        assert str(error) == SENTENCES["keep_entry"].format(position)


def test_more_than_a_thousand_keep_entries_are_refused_and_a_thousand_are_not(tmp_path):
    entries = ", ".join(f'"t{n}:args.k"' for n in range(1001))
    assert refusal(put(tmp_path, f"[record]\nkeep = [{entries}]\n")).key == "keep_many"
    entries = ", ".join(f'"t{n}:args.k"' for n in range(1000))
    config = load_config(put(tmp_path, f"[record]\nkeep = [{entries}]\n"))
    assert len(config.allowlist.entries) == 1000


def test_too_many_entries_are_refused_before_any_is_looked_at(tmp_path):
    entries = ", ".join(["1"] * 1001)
    assert refusal(put(tmp_path, f"[record]\nkeep = [{entries}]\n")).key == "keep_many"


def test_a_file_over_64_kib_is_refused_and_one_of_64_kib_is_read(tmp_path):
    over = b"#" * (64 * 1024 + 1)
    assert refusal(put(tmp_path, over)).key == "too_large"
    assert load_config(put(tmp_path, b"#" * (64 * 1024))) == Config(Allowlist.empty(), 64 * MIB)


def test_bytes_that_are_not_utf8_are_refused(tmp_path):
    error = refusal(put(tmp_path, b'[record]\nkeep = ["\xff"]\n'))
    assert error.key == "not_utf8"


def test_a_directory_is_not_a_config_file(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    (directory / "config.toml").mkdir(parents=True)
    assert refusal(directory).key == "not_regular"


def test_a_symlink_to_a_directory_is_not_a_config_file(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    (tmp_path / "real").mkdir()
    (directory / "config.toml").symlink_to(tmp_path / "real")
    assert refusal(directory).key == "not_regular"


def test_a_device_is_not_a_config_file(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    (directory / "config.toml").symlink_to("/dev/null")
    assert refusal(directory).key == "not_regular"


def test_a_fifo_is_refused_at_once_and_never_waited_for(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    os.mkfifo(directory / "config.toml")
    seen: list[BaseException | Config] = []

    def attempt() -> None:
        try:
            seen.append(load_config(directory))
        except BaseException as exc:
            seen.append(exc)

    started = time.monotonic()
    thread = threading.Thread(target=attempt, daemon=True)
    thread.start()
    thread.join(1.0)
    assert not thread.is_alive(), "load_config waited on a FIFO"
    assert time.monotonic() - started < 1.0
    assert isinstance(seen[0], ConfigError) and seen[0].key == "not_regular"


def test_a_symlink_that_points_nowhere_is_unreadable_not_absent(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    (directory / "config.toml").symlink_to(tmp_path / "missing")
    assert refusal(directory).key == "unreadable"


def test_a_symlink_loop_is_unreadable(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    (directory / "config.toml").symlink_to(directory / "config.toml")
    assert refusal(directory).key == "unreadable"


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_file_that_cannot_be_opened_is_unreadable(tmp_path):
    directory = put(tmp_path, "[record]\nmax_file_mb = 1\n")
    path = directory / "config.toml"
    path.chmod(0)
    try:
        error = refusal(directory)
    finally:
        path.chmod(0o600)
    assert error.key == "unreadable"
    assert str(error) == SENTENCES["unreadable"]


def test_a_failure_of_the_parser_that_is_not_a_toml_error_is_still_a_config_error(
    tmp_path, monkeypatch
):
    def broken(text):
        raise RuntimeError(f"quoted {SECRET}")

    monkeypatch.setattr("vetlayer.config.tomllib.loads", broken)
    error = refusal(put(tmp_path, "a = 1\n"))
    assert error.key == "bad_toml"
    assert SECRET not in str(error)


def test_an_error_that_is_not_ours_in_the_reader_is_still_a_config_error(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr("vetlayer.config.os.read", broken)
    assert refusal(put(tmp_path, "a = 1\n")).key == "unreadable"


def test_the_error_carries_only_its_key():
    error = ConfigError("max_file_mb")
    assert error.key == "max_file_mb"
    assert str(error) == SENTENCES["max_file_mb"]
    with pytest.raises(KeyError):
        ConfigError("no_such_key")


# Defaults and the happy path

DEFAULTS = Config(Allowlist.empty(), 64 * MIB)


def test_no_file_gives_the_defaults(tmp_path):
    assert load_config(tmp_path / "absent") == DEFAULTS
    assert load_config(tmp_path) == DEFAULTS


def test_a_directory_that_is_a_file_gives_the_defaults(tmp_path):
    (tmp_path / "plain").write_text("x")
    assert load_config(tmp_path / "plain") == DEFAULTS


@pytest.mark.parametrize(
    "text",
    ["", "\n", "# only a comment\n", "[record]\n"],
)
def test_an_empty_file_or_missing_tables_and_keys_give_the_defaults(tmp_path, text):
    assert load_config(put(tmp_path, text)) == DEFAULTS


def test_a_whole_file_is_read(tmp_path):
    directory = put(
        tmp_path,
        '[record]\nkeep = ["list_products:args.status", "*:args.limit"]\nmax_file_mb = 8\n',
    )
    config = load_config(directory)
    assert config.allowlist == Allowlist.parse(["list_products:args.status", "*:args.limit"])
    assert config.max_file_bytes == 8 * MIB


def test_the_limits_of_max_file_mb_are_read(tmp_path):
    assert load_config(put(tmp_path, "[record]\nmax_file_mb = 1\n")).max_file_bytes == MIB
    assert load_config(put(tmp_path, "[record]\nmax_file_mb = 1024\n")).max_file_bytes == 1024 * MIB


def test_a_total_that_is_set_can_be_told_from_none(tmp_path):
    for megabytes in (1, 10240, 1048576):
        config = load_config(put(tmp_path, f"[record]\nmax_total_mb = {megabytes}\n"))
        assert config == Config(max_total_bytes=megabytes * MIB)
    assert load_config(put(tmp_path, "[record]\n")).max_total_bytes is None
    assert DEFAULT_MAX_TOTAL_BYTES == 10 * 1024 * MIB  # what stands for None over HTTP


def test_a_symlink_to_a_regular_file_is_read(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    real = tmp_path / "elsewhere.toml"
    real.write_text("[record]\nmax_file_mb = 8\n")
    (directory / "config.toml").symlink_to(real)
    assert load_config(directory).max_file_bytes == 8 * MIB


def test_the_config_is_frozen_and_has_no_switch_for_redaction():
    with pytest.raises(AttributeError):
        DEFAULTS.max_file_bytes = 1  # type: ignore[misc]
    fields = {"allowlist", "max_file_bytes", "max_total_bytes", "guard", "require_recording"}
    assert set(Config.__dataclass_fields__) == fields


def test_the_word_upstream_in_a_comment_or_a_keep_entry_is_not_an_upstream_table(tmp_path):
    directory = put(
        tmp_path,
        "# the upstream comes from --stdio\n"
        '[record]\nkeep = ["get_upstream:args.status"]  # upstream\n',
    )
    assert load_config(directory).allowlist == Allowlist.parse(["get_upstream:args.status"])


def test_a_key_outside_any_table_is_refused_with_the_unknown_sentence(tmp_path):
    error = refusal(put(tmp_path, f'command = "{SECRET}"\n'))
    assert error.key == "unknown_table"
    assert "or key" in str(error)


def test_the_config_has_no_upstream():
    assert not hasattr(DEFAULTS, "upstream")
    assert not hasattr(Config, "upstream")


@pytest.mark.parametrize("key", ["redact", "redaction", "redact_off", "raw", "unredacted"])
def test_there_is_no_key_that_turns_redaction_off(tmp_path, key):
    directory = put(tmp_path, f"[record]\n{key} = false\n")
    assert refusal(directory).key == "unknown_record_key"


def test_loading_never_writes_or_changes_the_file(tmp_path):
    directory = put(tmp_path, "[record]\nmax_file_mb = 1\n")
    path = directory / "config.toml"
    path.chmod(0o640)
    before = path.stat()
    load_config(directory)
    after = path.stat()
    assert stat.S_IMODE(after.st_mode) == 0o640
    assert (after.st_mtime_ns, after.st_size) == (before.st_mtime_ns, before.st_size)
    assert sorted(p.name for p in directory.iterdir()) == ["config.toml"]


# Entries that would match nothing


@pytest.mark.parametrize(
    "entry",
    [
        " list_products:args.status",
        "list_products:args.status ",
        "*:args.status\n",
        "\t*:args.status",
        "list_products:args.sta\u0000tus",
        "list_pro\nducts:args.status",
        "list_products:args.sta\ttus",
        "list_products:args.status\u007f",
        "list_products:args.\u0085status",
        "\u3000*:args.status",
    ],
)
def test_a_keep_entry_with_a_space_at_an_end_or_a_control_character_is_refused(tmp_path, entry):
    text = f'[record]\nkeep = ["*:args.ok", {json.dumps(entry)}]\n'
    error = refusal(put(tmp_path, text))
    assert error.key == "keep_entry"
    assert str(error) == SENTENCES["keep_entry"].format(1)


def test_a_non_ascii_letter_inside_a_key_is_kept(tmp_path):
    config = load_config(put(tmp_path, '[record]\nkeep = ["list_products:args.größe"]\n'))
    assert config.allowlist == Allowlist.parse(["list_products:args.größe"])


def test_a_space_inside_an_entry_is_not_an_end(tmp_path):
    config = load_config(put(tmp_path, '[record]\nkeep = ["a tool:args.a key"]\n'))
    assert len(config.allowlist.entries) == 1


# The open


def test_the_file_is_opened_without_becoming_a_controlling_terminal(tmp_path, monkeypatch):
    directory = put(tmp_path, "")
    seen: list[int] = []
    real = os.open

    def spy(path, flags, *args, **kwargs):
        seen.append(flags)
        return real(path, flags, *args, **kwargs)

    monkeypatch.setattr("vetlayer.config.os.open", spy)
    load_config(directory)
    (flags,) = seen
    assert flags & os.O_NOCTTY and flags & os.O_NONBLOCK


def test_a_unix_socket_is_not_a_config_file(tmp_path):
    import socket
    import tempfile

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="vl") as short:
        directory = Path(short)
        sock = socket.socket(socket.AF_UNIX)
        try:
            try:
                sock.bind(str(directory / "config.toml"))
            except OSError:
                pytest.skip("this platform cannot bind a Unix socket here")
            assert refusal(directory).key == "not_regular"
        finally:
            sock.close()


@pytest.mark.parametrize("number", ["ENXIO", "ENODEV", "EOPNOTSUPP"])
def test_the_errors_open_gives_for_a_special_file_mean_not_regular(tmp_path, monkeypatch, number):
    import errno

    def refuse(*args, **kwargs):
        raise OSError(getattr(errno, number), "x")

    monkeypatch.setattr("vetlayer.config.os.open", refuse)
    assert refusal(put(tmp_path, "")).key == "not_regular"
