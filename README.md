# VetLayer

The vetting layer for MCP servers.

VetLayer reads the list of tools an MCP server offers (names, descriptions, parameters), checks it against a published set of design rules, and says what to change. It checks one server or a whole list of them, and it never calls a tool.

Everything runs on your machine. VetLayer sends no telemetry. It connects only to the servers you name, with one exception: a scan in which 20 servers in a row cannot be reached may also connect to two public hosts, to check this machine's own connection (see [Scanning many servers](https://github.com/vetlayer/vetlayer/blob/main/README.md#scanning-many-servers)). The `mcp` SDK depends on `opentelemetry-api`, which is the API package only; no SDK or exporter is installed, and VetLayer configures none.

## What 0.1.0 has

- `vetlayer lint` grades one server's tool definitions against the design rules. It runs nine of the fourteen rules, the ones that need only a tool list.
- `vetlayer scan` lints every server in a file and keeps a summary of the results.

Not released yet:

- recording an agent's sessions through a proxy
- a report over the recordings
- holding writes until a person confirms them

The code for these is in the package behind hidden commands; it is unfinished and unsupported, and will change.

## Install

VetLayer needs Python 3.12 or later. There are two ways to get it.

The first installs the `vetlayer` command into the current environment:

```
pip install vetlayer
```

The second runs it with uv, without installing it:

```
uvx vetlayer --version
```

With uv, put `uvx` in front of each command below.

## Lint a server

Give `vetlayer lint` one source: a server it starts over stdio, a server at a streamable HTTP address, or a saved tool list.

```
vetlayer lint --stdio "python server.py"
```

```
vetlayer lint --url https://your-server.example/mcp --header "Authorization: Bearer $TOKEN"
```

```
vetlayer lint --file tools-list.json
```

The exit code is 1 when a finding is critical and otherwise 0; `--fail-on warning` makes a warning count too. The exit code is 2 when the server or file cannot be read, when the command line is wrong (an unknown option, two sources, or `--verbose` with another format), when the `--output` file cannot be written, and when a `--url` server's reply repeats a checked `--header` value (one under a name such as `Authorization`, or one of 12 characters or more); nothing is printed or written in that last case. The default output is text. `--format json`, `markdown` or `html` prints that format instead, and `--output` writes the report to a file. `--verbose` adds the rules that were not run and what each needs; it applies to the text format only.

The text output has one group per rule that found something, in rule order, and a closing line with the totals and the exit code. This is a shortened sample from the invented bike shop in the repository's [`examples/bikeshop/`](https://github.com/vetlayer/vetlayer/tree/main/examples/bikeshop) (`vetlayer lint --stdio "python examples/bikeshop/server.py"` from a clone); the `...` lines stand for lines left out:

```
bikeshop: 9 tools

R1  Tools are tasks, not endpoints  (1 critical)
  critical  -  8 of 9 tools are named like REST endpoints (verb_noun or verb_noun_by_id): design tools around the tasks an agent carries out, not one per endpoint
...
26 findings: 5 critical, 21 warning. 9 of the 14 rules ran (--verbose lists the rest). Exit code 1: at least one finding is critical.
```

The fourteen rules are explained in the post at https://vetlayer.dev/posts/design-rules, and each rule has its own section at https://vetlayer.dev/rules.

## Three real reports

`vetlayer lint` was run against three public MCP servers on 2026-12-23. Each run used a key with the narrowest scope the vendor's dashboard offered. A lint run connects, asks for the tool list and disconnects. It never calls a tool. The exact request sequence is in [docs/examples/README.md](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/README.md#the-keys). These are the reports as the tool printed them, with two changes made afterwards: the wording of some findings was changed in the saved files, and Linear's report was recomputed from its saved tool list under newer rules, which took out three R11 warnings (see [docs/examples/README.md](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/README.md#how-they-were-made)). The servers were not contacted again.

| Server | Tools | Critical | Warning | Report |
| --- | --- | --- | --- | --- |
| GitHub, `https://api.githubcopilot.com/mcp/` | 47 | 18 | 47 | [Markdown](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/api.githubcopilot.com/report.md), [JSON](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/api.githubcopilot.com/report.json) |
| Linear, `https://mcp.linear.app/mcp` | 139 | 94 | 172 | [Markdown](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/mcp.linear.app/report.md), [JSON](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/mcp.linear.app/report.json) |
| Stripe, `https://mcp.stripe.com` | 11 | 1 | 8 | [Markdown](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/mcp.stripe.com/report.md), [JSON](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/mcp.stripe.com/report.json) |

Every finding below is about the tool definitions a server lists (names, descriptions, parameters), not about what happens when a tool is called.

**GitHub.** The server lists 47 tools, close to twice the budget of 25 the rules allow for an always-on surface, so the first question is which of them belong in the always-on set. In their definitions, 17 tools that look like writes have no confirmation parameter or propose/confirm tool and no idempotency key, and 27 descriptions are under 20 words.

**Linear.** The server lists 139 tools, more than five times the budget of 25. Its own annotations mark 93 of them with `destructiveHint`, which the rules read as a write; in their definitions, none of the 93 has a confirmation parameter, a propose/confirm tool or an idempotency key, though 3 of the 93 set `idempotentHint`, which R11 accepts in place of a key. Beyond that, 62 descriptions are under 20 words and 9 parameters are free-form objects such as `filter`.

**Stripe.** The server lists 11 tools, inside the budget of 25, and this is the shortest report of the three. `stripe_api_write` has a confirmation parameter, so the single critical finding is `send_stripe_feedback`, whose definition has none and no propose/confirm tool. The 8 warnings include 2 tools that take a free-form `parameters` object, `stripe_api_read` and `stripe_api_write`, and 2 descriptions under 20 words.

How the reports were made, how to reproduce them, and what a lint report cannot see are in [docs/examples/README.md](https://github.com/vetlayer/vetlayer/blob/main/docs/examples/README.md).

## Scanning many servers

`vetlayer scan` lints every server in a YAML file over streamable HTTP and keeps a small record of each result.

```
vetlayer scan --servers servers.yaml --out scan-out
```

To keep each tool list as served, so that rules can be rerun later without contacting any server, add `--save-tool-lists`:

```
vetlayer scan --servers servers.yaml --out scan-out --save-tool-lists
```

The servers file lists each server with a `name` and a `url`. An entry may also have `header_env`, the name of an environment variable whose value is sent to that server as `Authorization: Bearer <value>`. The file never holds a key: the format has no place for one, and a URL with userinfo or a query is refused.

If a server's reply repeats the key sent to it, or any 12 characters in a row of it, nothing is written for that server and its row is `error`.

```yaml
servers:
  - name: Bike shop tickets
    url: https://mcp.bikeshop.example/mcp
  - name: Bike shop staff
    url: https://staff.bikeshop.example/mcp
    header_env: BIKESHOP_STAFF_KEY
```

The output directory gets:

- `<host>/report.json` for each server whose status is `ok`. It is the same JSON that `vetlayer lint --format json` prints. The directory is named after the host, with the port, and with the path when two entries share a host; the `directory` column of `summary.csv` gives it. Each R9 and R11 finding in `report.json` carries, as its first evidence item, what marked the tool as a write.
- `<host>/tools-list.json`, only with `--save-tool-lists`: the server's name, version and tool list as served, with descriptions, schemas and annotations, in the shape `vetlayer lint --file` reads. Nothing from the request is in it.
- `summary.csv`, with one row per server, with a `message` for every status other than `ok`.

The columns of `summary.csv`, in order: `server`, `url`, `status`, `tools`, `critical`, `warning`, `info`, `worst_rule`, `linted_at`, `tools_with_hints`, `r9_annotation`, `r9_words`, `r11_annotation`, `r11_words`, `directory`, `message`.

Each row has one status:

- `ok`: the tool list was read and the report written.
- `auth_required`: the server answered HTTP 401 or 403.
- `unreachable`: no connection, or no answer in time.
- `compressed`: the server sent a compressed reply although the request asked for none; VetLayer reads uncompressed replies only.
- `error`: anything else, for example another HTTP status, a redirect to a different address, or a reply that is not a valid tool list.

A scan opens an MCP session with each server, reads its tool list and closes the session, the same requests `vetlayer lint --url` makes. It calls no tool. Without `--save-tool-lists` it stores the server's name and version, its tool names, each tool's description and parameters (name, type, description and enum values, cut to fixed limits), the three annotation hints and the findings; no raw schemas. With it, each answering server's tool list is also saved as served, with descriptions, schemas and annotations.

A scan runs four servers at a time, gives each attempt 15 seconds (`--timeout SECONDS` changes it; closing the session can add up to 5 more), and sends a `vetlayer-scan/<version>` user agent. A server that cannot be connected to is tried once more after a 2 second pause; a server that does not answer in time is not tried again. It reads at most 2000 tools and 16 MiB in all from a server.

**Long runs.** Rows are written as servers finish, so a run that stops can go on: `vetlayer scan --servers servers.yaml --out scan-out --resume` skips every server whose URL already has a row in `scan-out/summary.csv`, so a server that answered is never contacted again (two spellings of one URL, such as a different case or an explicit default port, count as one server). A last row that was cut short is dropped and its server is scanned again. Without `--resume`, an output directory whose `summary.csv` already holds a result row is refused before any server is contacted (exit code 2): use `--resume` or a new `--out` directory. With an empty or missing directory `--resume` is a normal first run, so one command line serves the first start and every restart. A resumed run uses the timeout it is given and the summary does not record it, so give the same value.

A scan keeps at most one connection at a time to a domain, and waits 1 second between the end of one connection and the start of the next. A domain is the last two labels of the host, lowercased (`api.shop.example.com` is `example.com`; an IP address or a host of one label is its own domain). It groups more than a list of registrable domains would, so every `co.uk` host is one domain, which only makes the scan slower for such hosts. The retry after a failure to connect is part of the same turn, so nothing else of that domain runs in between. A server that waits for its domain does not hold one of the four places: servers of other domains further down the list run meanwhile.

If 20 results in a row never reached their server (`unreachable`, whether no connection or no answer in time), the scan checks this machine's own connection: it connects to port 443 of `one.one.one.one` and `dns.google`, 5 seconds each at most, and sends nothing after the connection is made. If neither connects, the scan lets the entries already in flight finish and starts no new one: if any of them reaches its server, it keeps its row and the scan goes on. Otherwise the scan stops with exit code 3, takes the rows of those 20 back out of `summary.csv`, and says so on stderr. The entries of a stopped streak that never reached their server (the 20 taken back, and those in flight at the stop) have no row, and `--resume` scans them. If one connects, the scan goes on and counts again from zero. The outage stop does not apply behind a proxy: when `HTTPS_PROXY` or `ALL_PROXY` is set (in any letter case), a direct connection says nothing about the scan's path, so the scan does not check and goes on. Exit codes: 0 when the scan ran to the end, 2 when the file or the output directory cannot be used, 3 when the scan stopped because the connection of this machine is down.

Every 500 results of a run, and once more at the end, one line goes to stderr, for example `500 of 53444 done in this run: 280 ok, 170 auth_required, 30 unreachable, 1 compressed, 19 error; 0:02:15 elapsed`. The last line on stdout counts every row of `summary.csv`, earlier runs included, and says how many this run added: `3000 servers: 1694 ok, 998 auth_required, 91 unreachable, 2 compressed, 215 error (1200 in this run)`.

[`servers.yaml`](https://github.com/vetlayer/vetlayer/blob/main/servers.yaml) in the repository is a starting list. Its comments also explain how to scan the servers in the public MCP registry; that uses a script from the repository, so it needs a clone.

License: Apache 2.0.
