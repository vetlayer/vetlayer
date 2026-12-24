# Example reports

## What is here

One directory per server host. Each holds `report.json`, the same report `vetlayer lint --format json` prints, and `report.md`, the same report as Markdown. `report.json` holds the server's name and version as the server reported them; for each tool its name, description, parameters and annotation hints as served, cut to fixed limits; and Vetlayer's findings, each once, in `findings`, naming its tool, with its fix and its evidence. It holds no raw schemas. `report.md` shows the findings and the tools they name; it does not repeat the descriptions.

## How they were made

On 2026-12-23, with Vetlayer 0.0.1 at the commit that last changed these files. That version has nine static rules: R1, R2, R3, R4, R5, R6, R7, R9 and R11. Write detection reads a tool's annotations first (`readOnlyHint` true is a read, `destructiveHint` true is a write) and then a list of verbs in the tool's name that was calibrated on these three servers and on a sample of the public MCP registry, so these reports are among the cases the list was fitted to. The commands, with each key read from an environment variable and never typed:

```
vetlayer lint --url https://api.githubcopilot.com/mcp/ --header "Authorization: Bearer $GITHUB_MCP_TOKEN" --format json --output docs/examples/api.githubcopilot.com/report.json
vetlayer lint --url https://mcp.linear.app/mcp --header "Authorization: Bearer $LINEAR_API_KEY" --format json --output docs/examples/mcp.linear.app/report.json
vetlayer lint --url https://mcp.stripe.com --header "Authorization: Bearer $STRIPE_MCP_KEY" --format json --output docs/examples/mcp.stripe.com/report.json
```

All three servers accepted `Authorization: Bearer <key>`; no other header scheme was needed.

The findings follow the rules of the commit that last changed each file. The Linear report was recomputed on 2026-12-24 from the tool list saved on the 2026-12-23 run, with `vetlayer lint --file`; the server was not contacted again. The GitHub and Stripe reports did not change.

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

Each run used a key with the narrowest scope the vendor's dashboard offered. A lint run connects, asks for the tool list and disconnects. It never calls a tool. In detail, the handshake starts with a `server/discover` probe, which is sent a second time if the server asks for another protocol version. A server that answers the probe with a current protocol version gets nothing more; any other server gets `initialize` and then the notification `notifications/initialized`. Lint then reads the tool list with `tools/list`, following pages until the list ends, and closes the session. A server that keeps a session may also see a `GET` for its event stream, and sees a `DELETE` when the session closes. Each of those requests carries the `Authorization` header. The key is sent only to the server named in `--url`; it is not printed, logged or written to the report. Lint checks a header by its name: `Authorization`, `Proxy-Authorization`, `Cookie` and any header whose name contains `key`, `token`, `secret`, `auth` or `password`, in any letter case, are always checked, and any other header is checked when its value has 12 characters or more. If the server's reply repeats a checked `--header` value, or any 12 characters in a row of it, lint prints an error and no report. Nothing leaves your machine except those requests to the server you name.

## Your numbers may differ

A server can list different tools for different keys (scopes on a GitHub token, permissions on a Stripe key), and servers change, so a rerun may not match these files. The reports are a record of one run, not a standing grade.

## What a lint report cannot see

- Lint reads only the tool list: names, descriptions, input schemas and annotations. It does not call tools, so it knows nothing of results, errors, or how a client asks the person before a call.
- The write rules (R9, R11 and the ratio in R2) decide what is a write from the annotations a server sets, then from a fixed list of verbs in the tool's name, or as the first word of its description (the list is in `vetlayer/rules/words.py`). A write found only by `run`, `execute` or `resolve` is reported by R9 as a warning, because those verbs often name a computation or a lookup. R11 is quiet for a write whose annotations set `idempotentHint` to true. A tool with neither hint set to true and no listed verb is not counted either way. In these reports that leaves out, for example, `fork_repository` and `request_copilot_review` (GitHub). The Stripe report's "8 read tools for 2 write tools" is counted the same way.
- Lint reads what the annotations say; it cannot check that a tool marked `readOnlyHint` changes nothing, and it cannot tell whether a server confirms a write in some way the tool list does not show.
- R4 compares names and descriptions, not behaviour. Two tools it pairs (a `list_` and a `search_` tool for the same object, or tools with templated descriptions) may be different on purpose.
- Five more rules (R8, R10, R12, R13 and R14) need recorded sessions or server configuration, and are not in these reports.

## Refreshing

Rerun the commands above, commit the new files, and update the table in the top-level `README.md`. A test compares the table and the numbers in the three paragraphs with the JSON.
