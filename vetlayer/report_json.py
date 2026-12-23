"""The JSON text of a report, shared by `lint --format json` and `scan`."""

import json

from vetlayer.render import Report


def report_json(report: Report) -> str:
    """The report as indented JSON ending in a newline.

    `ensure_ascii` keeps control and non-ASCII characters escaped, so the raw text is safe to
    show in a terminal while the parsed values stay exact.
    """
    return json.dumps(report.model_dump(), indent=2, ensure_ascii=True) + "\n"
