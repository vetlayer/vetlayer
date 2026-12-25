# Recorded bike-shop sessions

Four sessions of an invented client against the invented bike-shop server in
`examples/bikeshop/server.py`, recorded through `vetlayer proxy` and redacted by the recorder
as it stands. They are the regression suite for the session recorder, the index and the report.

This folder is what a `.vetlayer` directory holds, less the secret salt and the index:
`config.toml` and `sessions/<id>.jsonl`.

## How they were made

```
uv run python tests/fixtures/sessions/record_bikeshop.py OUT_DIR
```

The script drives the proxy with the `mcp` SDK's stdio client and no model, runs four scripts
(`triage`, `retry`, `blind_write` and `discover`, defined in the script) and writes `config.toml`, a fixed
salt and the session files into `OUT_DIR`. The session files here were copied from such a run
and are not edited by hand. The salt is a sentence in the script and is not committed.

## Two modes of the client

`triage`, `retry` and `blind_write` are recorded in the SDK client's `legacy` mode: the session
opens with `initialize`, and the client's name, version and protocol, and the server's name,
version and protocol, are on the `initialize` request and its answer. `discover` is recorded
in the client's default mode: it opens with `server/discover`, and says who it is in the
`_meta` of every request, and the server answers the same way. The file shows the client's
name and version and the protocol (`2026-07-28`) on the first request, the server's name on the
first answer (its version is empty, so a marker), and nothing of `_meta` beyond that. It is a
short read-only session: one `tools/list`, then `get_tickets` (a kept `status`),
`get_ticket_by_id` and `get_customer_by_id`. Its `sessions` row in `expected_index.json` has
the client, its version and the protocol filled, as the other three have.

## No real data

Everything the server and the scripts say is made up. The recorder keeps only the values on
the `keep` list of `config.toml` (status and priority, which are enum-like) and writes a size
marker for every other value. No path, user name, host name or environment value is in the
files; `tests/test_session_fixtures.py` checks that.

## What varies between recordings

Session ids (and so the file names), timestamps (`t`), durations (`ms`) and the package
version in `session_start`. Everything else, including `args_hash`, is the same on every
recording, and the tests compare a new recording with these files on that basis.
