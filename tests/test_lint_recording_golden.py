"""The report of `lint --from-recording` on the four committed bike-shop sessions, in every
format, alone and beside the saved tool list of the bike shop, as the files under
`tests/fixtures/recording_output/` hold it.

The limits are set low (`--max-calls 4 --max-result-bytes 700`) so that R12 and R14 have
something to say. Regenerate the files with `uv run python tests/test_lint_recording_golden.py`
and review the diff.
"""

import shutil
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "fixtures" / "recording_output"
COMMITTED = HERE / "fixtures" / "sessions" / "bikeshop"
BIKESHOP = HERE / "fixtures" / "bikeshop.json"
LIMITS = ["--max-calls", "4", "--max-result-bytes", "700"]
EXTENSIONS = {"text": "txt", "json": "json", "markdown": "md", "html": "html"}
CASES = [
    (name, fmt, [] if name == "alone" else ["--file", str(BIKESHOP)])
    for name in ("alone", "beside")
    for fmt in EXTENSIONS
]


def copy_recordings(into: Path) -> Path:
    directory = into / "rec"
    directory.mkdir()
    shutil.copytree(COMMITTED / "sessions", directory / "sessions")
    shutil.copy(COMMITTED / "config.toml", directory / "config.toml")
    return directory


def produce(directory: Path, fmt: str, source: list[str]) -> str:
    from test_cli import invoke

    result = invoke("lint", "--from-recording", str(directory), *source, *LIMITS, "--format", fmt)
    assert result.stderr == ""
    return result.stdout


@pytest.mark.parametrize(("name", "fmt", "source"), CASES, ids=lambda v: str(v)[:20])
def test_the_report_is_the_golden_file(tmp_path, name, fmt, source):
    golden = GOLDEN / f"{name}.{EXTENSIONS[fmt]}"
    committed = golden.read_text(encoding="utf-8")
    assert committed == produce(copy_recordings(tmp_path), fmt, source), (
        f"{golden.name} differs from the report; regenerate it with "
        "`uv run python tests/test_lint_recording_golden.py` and review the diff."
    )


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    GOLDEN.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        directory = copy_recordings(Path(scratch))
        for name, fmt, source in CASES:
            text = produce(directory, fmt, source)
            (GOLDEN / f"{name}.{EXTENSIONS[fmt]}").write_text(text, encoding="utf-8")
