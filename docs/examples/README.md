# Example reports

## What is here

One directory per server host. Each holds `report.json`, the full report in the same shape `vetlayer lint --format json` always prints, and `report.md`, the same report as Markdown. They contain the server's name and version string as the server reported them, its tool names, the parameter names quoted in findings, and Vetlayer's findings. They contain no tool descriptions and no schemas.

## How they were made

On 2026-12-23, with Vetlayer 0.0.1 at the commit that added these files. That version has nine static rules: R1, R2, R3, R4, R5, R6, R7, R9 and R11. The commands, with each key read from an environment variable and never typed:

```
vetlayer lint --url https://api.githubcopilot.com/mcp/ --header "Authorization: Bearer $GITHUB_MCP_TOKEN" --format json --output docs/examples/api.githubcopilot.com/report.json
vetlayer lint --url https://mcp.linear.app/mcp --header "Authorization: Bearer $LINEAR_API_KEY" --format json --output docs/examples/mcp.linear.app/report.json
vetlayer lint --url https://mcp.stripe.com --header "Authorization: Bearer $STRIPE_MCP_KEY" --format json --output docs/examples/mcp.stripe.com/report.json
```

All three servers accepted `Authorization: Bearer <key>`; no other header scheme was needed.

To render the Markdown from the saved JSON without calling the server again:

```python
from pathlib import Path

from vetlayer.render import Report, to_markdown

for host in ("api.githubcopilot.com", "mcp.linear.app", "mcp.stripe.com"):
    folder = Path("docs/examples") / host
    report = Report.model_validate_json((folder / "report.json").read_text())
    (folder / "report.md").write_text(to_markdown(report), newline="")
```

The committed `report.md` files were rendered from the committed `report.json` files. A test, `tests/test_examples.py`, reports an error if they stop matching.

## The keys

Each key was read-only. Lint opens an MCP session (a `server/discover` probe, then `initialize` if the server does not answer the probe), reads the tool list with `tools/list`, following pages until the list ends, and closes the session. It never calls a tool, so it cannot change anything on the server. Each of those requests carries the `Authorization` header. The key is sent only to the server named in `--url`; it is not printed, logged or written to the report. Nothing leaves your machine except those requests to the server you name.

## Your numbers may differ

A server can list different tools for different keys (scopes on a GitHub token, permissions on a Stripe key), and servers change, so a rerun may not match these files. The reports are a record of one run, not a standing grade.

## What a lint report cannot see

- Lint reads only the tool list: names, descriptions and input schemas. It does not call tools, so it knows nothing of results, errors, or how a client asks the person before a call.
- The write rules (R9, R11 and the ratio in R2) recognise a write by a fixed list of verbs in the tool's name, or as the first word of its description: create, update, delete, send, post, approve, pay, put, patch, remove, add, set, cancel. A tool named with another verb is not counted as a write. In these reports that leaves out, for example, `merge_pull_request` and `push_files` (GitHub), `RestoreIssue` and `RunAutomation` (Linear) and `stripe_api_write` (Stripe). So each report counts fewer writes than the server has, and the Stripe report's "7 read tools for 1 write tool" is counted the same way.
- Lint does not read tool annotations (`readOnlyHint`, `destructiveHint`) yet, and it cannot tell whether a server confirms a write in some way the tool list does not show.
- R4 compares names and descriptions, not behaviour. Two tools it pairs (a `list_` and a `search_` tool for the same object, or tools with templated descriptions) may be different on purpose.
- Five more rules (R8, R10, R12, R13 and R14) need recorded sessions or server configuration, and are not in these reports.

## Refreshing

Rerun the commands above, commit the new files, and update the table in the top-level `README.md`. A test compares the table and the numbers in the three paragraphs with the JSON.
