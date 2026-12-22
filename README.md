# Vetlayer

Vetlayer vets the MCP server your customers' AI agents use.

- `vetlayer lint` grades your server's tool definitions against a published set of design rules.
- `vetlayer proxy` records every agent session as a replayable trajectory; `vetlayer report` shows per-tool usage, error rates and outcomes.
- `vetlayer guard` holds write operations until a person confirms them.

Everything runs on your machine. Nothing leaves it. The `mcp` SDK depends on `opentelemetry-api`, which is the API package only; no SDK or exporter is installed, Vetlayer configures none, and nothing is sent.

Status: pre-release. The design rules are published first; the tools follow. Watch this repository or check back in early 2027.

License: Apache 2.0.
