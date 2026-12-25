"""The line `report` and `lint --from-recording` print when the folder holds more session files
than the index reads is made in one place."""

from vetlayer.index import OVER_CAP
from vetlayer.report import over_cap_line


def test_the_line_gives_both_counts():
    assert over_cap_line(5, 3) == f"vetlayer: {OVER_CAP} (5 in the folder, 3 read)"
