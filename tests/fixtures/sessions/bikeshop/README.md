# Recorded bike-shop sessions

Three sessions of an invented client against the invented bike-shop server in
`examples/bikeshop/server.py`, recorded through `vetlayer proxy` and redacted by the recorder
as it stands. They are the regression suite for the session recorder, the index and the report.

This folder is what a `.vetlayer` directory holds, less the secret salt and the index:
`config.toml` and `sessions/<id>.jsonl`.

## How they were made

```
uv run python tests/fixtures/sessions/record_bikeshop.py OUT_DIR
```

The script drives the proxy with the `mcp` SDK's stdio client and no model, runs three scripts
(`triage`, `retry`, `blind_write`, defined in the script) and writes `config.toml`, a fixed
salt and the session files into `OUT_DIR`. The session files here were copied from such a run
and are not edited by hand. The salt is a sentence in the script and is not committed.

## No real data

Everything the server and the scripts say is made up. The recorder keeps only the values on
the `keep` list of `config.toml` (status and priority, which are enum-like) and writes a size
marker for every other value. No path, user name, host name or environment value is in the
files; `tests/test_session_fixtures.py` checks that.

## What varies between recordings

Session ids (and so the file names), timestamps (`t`), durations (`ms`) and the package
version in `session_start`. Everything else, including `args_hash`, is the same on every
recording, and the tests compare a new recording with these files on that basis.
