"""Check that a release tag is exactly `v` plus the version in pyproject.toml.

Usage: python scripts/check_release_tag.py --tag TAG
       python scripts/check_release_tag.py --rehearsal

Exits 0 when the tag matches (or for `--rehearsal`, which names the version and checks no
tag), 1 when it does not, and 2 for any other arguments. The mode comes from the first
argument only; the value after `--tag` is just text to compare, whatever it looks like. A tag
name comes from outside the repository, so it is cleaned to one printable line and cut at 80
characters before it is printed.
"""

import sys
import tomllib
from pathlib import Path

TAG_LIMIT = 80
USAGE = "usage: check_release_tag.py --tag TAG | --rehearsal"


def project_version() -> str:
    path = Path(__file__).resolve().parent.parent / "pyproject.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"]


def one_line(text: str) -> str:
    """`text` with every non-printable character replaced by a space, cut at TAG_LIMIT."""
    return "".join(c if c.isprintable() else " " for c in text)[:TAG_LIMIT]


def main(argv: list[str]) -> int:
    if argv == ["--rehearsal"]:
        print(f"rehearsal: pyproject.toml version is {project_version()}; no tag checked")
        return 0
    if len(argv) != 2 or argv[0] != "--tag":
        print(USAGE, file=sys.stderr)
        return 2
    version = project_version()
    tag = argv[1]
    if tag == f"v{version}":
        print(f"tag v{version} matches pyproject.toml version {version}")
        return 0
    print(f"tag '{one_line(tag)}' is not v{version}, the pyproject.toml version", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
