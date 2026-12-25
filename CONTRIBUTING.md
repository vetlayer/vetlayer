# Contributing

Thanks for looking. VetLayer is early and small, and the rules below exist to keep it that way until it is not.

## Provenance

VetLayer is written from first principles and from publicly available writing about MCP servers. Contributions must be your own work or work you have the right to contribute under Apache 2.0. Do not contribute code, prompts, tool definitions or documentation copied from any private system you do not have the right to share.

Example data in this repository is for an invented product (a bike-shop ticketing tool). Keep it that way: no real company's tools, names or data in fixtures, examples or tests.

## How changes land

- Open an issue first for anything bigger than a bug fix. Lint rules in particular need a short argument for why the rule is true and a fixture pair (one tool list that must trigger it, one that must not).
- Every rule and every report feature ships with tests. A rule that fires on another rule's clean fixture fails the build.
- `uv run pytest`, `ruff check`, `ruff format --check` and `gitleaks detect` must pass.
- `uv run pytest -n 4 --dist worksteal` runs the same tests in four processes, as CI does.
- Commits are small and named after what they do.

## Security

Report a vulnerability in private, as [SECURITY.md](SECURITY.md) says, not in a public issue. Examples are a way for `lint` or `scan` to leak a key and, in the unreleased proxy and guarded writes, a way to leak credentials, widen scope, or execute a write without confirmation.

## Maintainer

Nick Wisehart (github.com/nwisehart). Pushes from agent sessions go out only with the maintainer's approval; releases are cut by the maintainer only.
