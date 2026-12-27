# Recorded bike-shop sessions with the guard on

Three sessions of an invented client against the invented bike-shop server in
`examples/bikeshop/server.py`, recorded through `vetlayer proxy` with a `[guard]` table in
`config.toml`. They are the regression suite for what the recording, the index and the report
say about the guard.

This folder is what a `.vetlayer` directory holds, less the secret salt and the index:
`config.toml` and `sessions/<id>.jsonl`.

## How they were made

```
uv run python tests/fixtures/sessions/record_bikeshop.py --guard OUT_DIR
```

The script drives the proxy with the `mcp` SDK's stdio client and no model, and runs three
scripts (`confirmed`, `abandoned` and `refused`, defined in the script). The session files here
were copied from such a run and are not edited by hand. The salt is a sentence in the script
and is not committed.

## What the sessions hold

The guard list names `delete_ticket`, `post_tickets` and `put_ticket_by_id`. The tool list
also classes `post_ticket_comments` as a write, and it is left off the guard list on purpose.

- `confirmed`: a read, a `delete_ticket` that is held, and the same call with the token of the
  proposal, which is confirmed and answered by the server.
- `abandoned`: a `post_tickets` that is held and never confirmed, then a read.
- `refused`: a `delete_ticket` held and confirmed; the same token once more (`used`); another
  `delete_ticket` held, and its token with other arguments (`other_arguments`); a token the
  guard never gave (`unknown_token`); and a `post_ticket_comments`, which is not guarded and
  goes through.

In each file `session_start` has `"guard": true`, and the `guard` event right after it has the
names on the guard list. The request event of a call the guard decided has `guard` (`held`,
`confirmed` or `refused`) and, when refused, `cause`. The proxy's own answer to a held or
refused call is the `response` event with `"from": "proxy"` right after it: `ok` false, the
size, and the types and lengths of its content, with nothing of the proposal's text. A
confirming call has the same `args_hash` as the held call it confirms.

## No token, no real data

No confirmation token is in these files. The recorder never writes the token parameter (a
confirming call shows it as one `<redacted:key>`), and the script keeps a token only in a
variable between two steps. `tests/test_session_fixtures_guard.py` scans every file under
`tests/fixtures/sessions/` for anything of a token's shape. Everything the server and the
scripts say is made up, and only the values on the `keep` list of `config.toml` are kept.

## What varies between recordings

Session ids (and so the file names), timestamps (`t`), durations (`ms`) and the package
version in `session_start`. Everything else, including `args_hash`, is the same on every
recording.
