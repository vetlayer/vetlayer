# Vetlayer

Vetlayer vets the MCP server your customers' AI agents use.

- `vetlayer lint` grades your server's tool definitions against a published set of design rules.
- `vetlayer proxy` records every agent session as a replayable trajectory; `vetlayer report` shows per-tool usage, error rates and outcomes.
- `vetlayer guard` holds write operations until a person confirms them.

Everything runs on your machine. Nothing leaves it. The `mcp` SDK depends on `opentelemetry-api`, which is the API package only; no SDK or exporter is installed, Vetlayer configures none, and nothing is sent.

## Three real reports

`vetlayer lint` was run against three public MCP servers on 2026-12-23, each with a read-only key. These are the reports as the tool printed them; nothing was edited.

| Server | Tools | Critical | Warning | Report |
| --- | --- | --- | --- | --- |
| GitHub, `https://api.githubcopilot.com/mcp/` | 47 | 16 | 45 | [Markdown](docs/examples/api.githubcopilot.com/report.md), [JSON](docs/examples/api.githubcopilot.com/report.json) |
| Linear, `https://mcp.linear.app/mcp` | 139 | 73 | 154 | [Markdown](docs/examples/mcp.linear.app/report.md), [JSON](docs/examples/mcp.linear.app/report.json) |
| Stripe, `https://mcp.stripe.com` | 11 | 1 | 7 | [Markdown](docs/examples/mcp.stripe.com/report.md), [JSON](docs/examples/mcp.stripe.com/report.json) |

**GitHub.** Forty-seven tools is close to twice the budget of 25 the rules allow for an always-on surface, so the first question is which tools an agent needs loaded all the time. Fifteen tools that create, update or delete something take no confirmation step and no idempotency key, and 27 descriptions are under twenty words.

**Linear.** At 139 tools the surface is more than five times the budget, and most of the report follows from that. Seventy-two write tools take no confirmation step and no idempotency key, 62 descriptions are under twenty words, and nine parameters are free-form objects such as `filter`.

**Stripe.** Eleven tools, inside the budget, and the shortest report of the three. The one critical finding is `send_stripe_feedback`, which sends without a confirmation step; the warnings are about two general API tools that take a free-form `parameters` object, two short descriptions, and a pair of tools that read as the same action.

How the reports were made, how to reproduce them, and what a lint report cannot see are in [docs/examples/README.md](docs/examples/README.md).

Status: pre-release. The design rules are published first; the tools follow. Watch this repository or check back in early 2027.

License: Apache 2.0.
