"""The JSON text of a report, shared by `lint --format json` and `scan`."""

import json

from vetlayer.render import Report


def report_json(report: Report) -> str:
    """The report as indented JSON ending in a newline.

    `ensure_ascii` keeps control and non-ASCII characters escaped, so the raw text is safe to
    show in a terminal while the parsed values stay exact. The `recordings` field is left out
    when the run read no recordings.
    """
    data = report.model_dump()
    if report.recordings is None:
        del data["recordings"]
    return json.dumps(data, indent=2, ensure_ascii=True) + "\n"
