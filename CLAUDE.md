# Working in this repository

Read `README.md` and `CONTRIBUTING.md` first.

## Rules for agent sessions

- Tests first. A lint rule is not done without `tests/fixtures/<rule>/bad.json` and `clean.json`. A report feature is not done without an expected-output test.
- Keep `uv run pytest`, `ruff check`, `ruff format --check` and `gitleaks detect` green before every commit.
- Commit small with messages that name the task, on a branch named for the task. A push or a tag prompts the maintainer for approval (settings.json); wait for it, never work around it. `main` is protected: open a pull request and the maintainer merges. Releases and package publishes are the maintainer's alone. Never push to `main`, never force-push.
- Example data is the invented bike shop in `examples/bikeshop/`. Never add a real company's tools, names, or data.
- Anything touching `guard` (confirmation tokens, scope passthrough) gets a refusal test for every failure path before the happy path is written.
- The `mcp` version is pinned by `uv.lock`. Change the locked version only in its own branch, with the tests run against it.
- Nothing leaves the user's machine. Do not add telemetry, update checks, or uploads of any kind. The hosted upload, if it ever exists, is a separate, explicit, documented command.

## Layout (once code exists)

```
vetlayer/           package
  surface.py     connect, list, normalize
  rules/         one module per rule, registry in __init__.py
  openapi.py     optional spec mapping for R1
  proxy/         stdio.py, http.py
  record.py      JSONL trajectory writer, redaction
  index.py       SQLite index, reindex
  report.py      report queries and rendering
  guard.py       confirmation protocol
  playbook.py    playbook format and test
  cli.py         Typer app
tests/
  fixtures/      per-rule bad.json and clean.json; recorded sessions
examples/bikeshop/
docs/
```
