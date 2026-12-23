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

Status: pre-release. The design rules are published first; the tools follow. Watch this repository or check back in early 2027.

License: Apache 2.0.
