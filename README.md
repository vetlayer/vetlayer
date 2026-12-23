# Vetlayer

Vetlayer vets the MCP server your customers' AI agents use.

- `vetlayer lint` grades your server's tool definitions against a published set of design rules.
- `vetlayer proxy` records every agent session as a replayable trajectory; `vetlayer report` shows per-tool usage, error rates and outcomes.
- `vetlayer guard` holds write operations until a person confirms them.

Everything runs on your machine. Nothing leaves it. The `mcp` SDK depends on `opentelemetry-api`, which is the API package only; no SDK or exporter is installed, Vetlayer configures none, and nothing is sent.

## Three real reports

`vetlayer lint` was run against three public MCP servers on 2026-12-23. Each run used a key with the narrowest scope the vendor's dashboard offered; lint only calls `initialize` and `tools/list`, so no tool was invoked and nothing was written. These are the reports as the tool printed them; nothing was edited.

| Server | Tools | Critical | Warning | Report |
| --- | --- | --- | --- | --- |
| GitHub, `https://api.githubcopilot.com/mcp/` | 47 | 18 | 47 | [Markdown](docs/examples/api.githubcopilot.com/report.md), [JSON](docs/examples/api.githubcopilot.com/report.json) |
| Linear, `https://mcp.linear.app/mcp` | 139 | 94 | 175 | [Markdown](docs/examples/mcp.linear.app/report.md), [JSON](docs/examples/mcp.linear.app/report.json) |
| Stripe, `https://mcp.stripe.com` | 11 | 1 | 8 | [Markdown](docs/examples/mcp.stripe.com/report.md), [JSON](docs/examples/mcp.stripe.com/report.json) |

Every finding below is about the tool definitions a server lists (names, descriptions, parameters), not about what happens when a tool is called.

**GitHub.** The server lists 47 tools, close to twice the budget of 25 the rules allow for an always-on surface, so the first question is which tools an agent needs loaded all the time. In their definitions, 17 write tools have no confirmation parameter or propose/confirm tool and no idempotency key, and 27 descriptions are under 20 words.

**Linear.** The server lists 139 tools, more than five times the budget of 25. Its own annotations mark 93 of them with `destructiveHint`, which the rules read as a write; in their definitions, none of the 93 has a confirmation parameter, a propose/confirm tool or an idempotency key. Beyond that, 62 descriptions are under 20 words and 9 parameters are free-form objects such as `filter`.

**Stripe.** The server lists 11 tools, inside the budget of 25, and this is the shortest report of the three. The general write tool, `stripe_api_write`, has a confirmation parameter, so the single critical finding is `send_stripe_feedback`, whose definition has none and no propose/confirm tool. The 8 warnings include 2 general API tools that take a free-form `parameters` object and 2 descriptions under 20 words.

How the reports were made, how to reproduce them, and what a lint report cannot see are in [docs/examples/README.md](docs/examples/README.md).

## Scanning many servers

`vetlayer scan` lints every server in a YAML file over streamable HTTP and keeps a small record of each result.

```
vetlayer scan --servers servers.yaml --out scan-out
```

The servers file lists each server with a `name` and a `url`. An entry may also have `header_env`, the name of an environment variable whose value is sent to that server as `Authorization: Bearer <value>`. The file never holds a key: the format has no place for one, and a URL with userinfo or a query is refused.

```yaml
servers:
  - name: Bike shop tickets
    url: https://mcp.bikeshop.example/mcp
  - name: Bike shop staff
    url: https://staff.bikeshop.example/mcp
    header_env: BIKESHOP_STAFF_KEY
```

The output directory gets:

- `<host>/report.json` for each server that answered. It is the same JSON that `vetlayer lint --format json` prints.
- `<host>/write_indicators.json`, which says for each R9 and R11 finding whether an annotation or which verb in the tool name marked the tool as a write.
- `summary.csv`, with one row per server and a `message` for any server that did not answer.

The columns of `summary.csv`, in order: `server`, `url`, `status`, `tools`, `critical`, `warning`, `info`, `worst_rule`, `linted_at`, `tools_with_hints`, `r9_annotation`, `r9_words`, `r11_annotation`, `r11_words`, `directory`, `message`.

Each row has one status:

- `ok`: the server answered and its report was written.
- `auth_required`: the server answered HTTP 401 or 403.
- `unreachable`: the server could not be reached or did not answer in time.
- `error`: the server answered, but its reply could not be linted.

A scan runs four servers at a time, waits 15 seconds per attempt, makes at most two retries of a server that cannot be reached, and sends a `vetlayer-scan/<version>` user agent. It sends only the MCP handshake and `tools/list`, calls no tool, and stores no descriptions or schemas.

`servers.yaml` in this repository is a starting list. Its comments also explain how to scan the servers in the public MCP registry.

Status: pre-release. The design rules are published first; the tools follow. Watch this repository or check back in early 2027.

License: Apache 2.0.
