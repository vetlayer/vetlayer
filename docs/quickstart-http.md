# In front of an MCP server over HTTP

`vetlayer proxy` in front of an HTTP server is not released yet and may change.

Try it with a small example server, then read what changes with a real one.

## What you get

```
client -> load balancer -> VetLayer -> your MCP server
```

VetLayer is a proxy here, called the layer below. It does two things:

- **Guard:** it holds each call of a tool you list, and passes it on only when it comes a second time with a token made for exactly that call. In the tool list, each guarded tool gets the argument `confirm_token` and a few words about it.
- **Recording:** it writes which tools were called and what the guard decided to a file on your machine. Tool and argument names, the client's name and salted hashes of the arguments are always written, argument values only if you name them in the config.

Calls of other tools are not held. They are refused when a server could read them in two ways, such as inside a batch, or under a name that differs from a guarded one only in case, hyphens or underscores.

## Try it

You need macOS or Linux, `git` and [`uv`](https://docs.astral.sh/uv/). Release 0.1.0 cannot do this yet, so use a clone:

```sh
git clone https://github.com/vetlayer/vetlayer
cd vetlayer
uv sync
```

Open three terminals in that folder.

**Terminal 1: the server.** It is an invented bike shop with nine tools and no sign-in. Its made-up data is in memory. Leave it running.

```sh
uv run python examples/bikeshop/server.py --http 9101
```

**Terminal 2: the layer.** Its folder holds the config and later the recordings. The config guards one tool:

```sh
mkdir -p tryout
cat > tryout/config.toml <<'EOF'
[guard]
tools = ["delete_ticket"]
EOF
```

```sh
uv run vetlayer proxy --upstream-url http://127.0.0.1:9101/mcp --listen 127.0.0.1:9102 --dir tryout --require-guard
```

It prints one line and keeps running:

```
vetlayer proxy: listening on port 9102.
```

Keep `--require-guard`: it stops the layer from starting when the config lists no tool. Without it and without a config, the layer starts with no guard.

**Terminal 3: a client.** It uses the MCP Python SDK, which `uv sync` has installed:

```sh
cat > tryout/client.py <<'EOF'
import asyncio
import re

from mcp import Client


async def main():
    # "legacy" is the older way to connect, in which the server gives each client a session id.
    # The bike shop has no sign-in, so the guard needs that id to know who asks.
    async with Client("http://127.0.0.1:9102/mcp", mode="legacy") as shop:

        async def call(tool, **arguments):
            result = await shop.call_tool(tool, arguments)
            print(f"--- {tool}\n{result.content[0].text}\n")
            return result.content[0].text

        await shop.list_tools()
        held = await call("delete_ticket", ticket_id=3)
        await call("get_ticket_by_id", ticket_id=3)
        token = re.search(r"token: (\S+)", held)[1]
        await call("delete_ticket", ticket_id=3, confirm_token=token)
        await call("get_ticket_by_id", ticket_id=3)


asyncio.run(main())
EOF
```

## One held write

Run the client in terminal 3:

```sh
uv run python tryout/client.py
```

First it asks to delete ticket 3. The server does not get that call. Terminal 1 does show a request: the layer asks the server whether it accepts this client. Without a yes in 5 seconds, a guarded call is refused. Here the layer answers with a proposal and a token:

```
--- delete_ticket
Nothing was done. VetLayer is holding this call until it is confirmed.

Proposal:
  Tool: delete_ticket
  "ticket_id": 3

Confirmation token: Zk3v...
The token works once and lasts 300 seconds.

Next: show the proposal to the user. If the user agrees, send the same call again with the token added as the argument "confirm_token".
```

The next call shows that ticket 3 is still there. Then the same delete goes out with the token, and the ticket is gone:

```
--- delete_ticket
{"deleted": 3}

--- get_ticket_by_id
Error executing tool get_ticket_by_id: Ticket 3 not found
```

The server never sees the token. It does not work for another ticket number, and trying uses it up. To change how long it lasts, set `expires_s` under `[guard]`, from 30 to 3600.

This script says yes by itself. A real agent should ask its user first, but VetLayer cannot make it do so. A client on the newest version of MCP (2026-07-28) that can show forms gets one for its user, in place of the token and the added argument.

The same calls in the recording:

```sh
uv run vetlayer report --dir tryout
```

Section 9 of the report is about the guard:

```
  Calls held: 1
  Calls confirmed: 1
  Calls refused: 0

  Tool           Held  Confirmed  Refused
  delete_ticket     1          1        0
```

The recording is in `tryout/sessions`, one JSON object a line. To keep the ticket number in it, add `keep = ["delete_ticket:args.ticket_id"]` under `[record]` in the config, then restart the layer.

To clean up, press Ctrl-C in terminals 1 and 2, then:

```sh
rm -r tryout
```

## In front of your own server

Run the layer on the same machine as the server. Make a folder `vetlayer-data` with a `config.toml` that lists your tools, then start the layer with your server's address and public name:

```sh
uv run vetlayer proxy --upstream-url http://127.0.0.1:9101/mcp --listen 127.0.0.1:9102 --allow-host mcp.example.com --dir vetlayer-data --require-guard
```

If a name in your config is not in the server's tool list, the layer prints a line once a client has listed the tools.

Use plain HTTP between layer and server: each request gets its own connection, and with TLS its own handshake. On a laptop the layer added about 1.4 ms to a request.

Then check:

1. **Nobody can reach the server around the layer**, or it has no guard. Let the server listen on `127.0.0.1`. If a load balancer on another machine sends sign-in pages straight to it (point 2), let it listen where only that machine can reach it.
2. **The load balancer sends everything to the layer.**
   - The path stays the same, to the letter: `/mcp/` is not `/mcp`. The layer relays that path and `/.well-known/`, and answers 404 to the rest. A server with the older SSE transport, which has two paths, does not work behind it.
   - If your server has its own sign-in pages, send exactly those paths, such as `/authorize` and `/token`, straight to it. Never send only `/mcp` to the layer and the rest to the server: one made with the MCP Python SDK reads `/%6dcp` as `/mcp`, and a call sent there would miss the guard.
   - The layer has no page for health checks. Let the load balancer check that the port accepts a connection.
3. **The load balancer keeps `Host`.** The layer passes `Host` and `X-Forwarded-*` on as they came. A server that trusts `X-Forwarded-*` only from the load balancer now has to trust the layer's address.
4. **The layer accepts your name.** It has no TLS of its own.
   - Load balancer on the same machine: on `127.0.0.1` the layer answers 403 to a `Host` that is not local, unless `--allow-host` names it. If web pages call your server, add `--allow-origin https://app.example.com` too.
   - Load balancer on another machine: give `--listen` an IP address it can reach, and leave out `--allow-host`. The layer then checks neither `Host` nor `Origin`, and anyone who can reach that port can reach the server.
5. **The server accepts your name.** One made with the MCP Python SDK that listens on `127.0.0.1` answers 421 to another `Host` and 403 to another `Origin`. List yours in `allowed_hosts` and `allowed_origins` of its `transport_security` setting.
6. **The guard can tell callers apart.** It goes by the `Authorization` header, or else by the session id.
   - Clients that share one `Authorization` value are one caller: each can confirm what another was asked.
   - A client whose access token was refreshed is a new caller, and has to ask again for a held call.
   - Without either, guarded calls are refused. The newest version of MCP has no session id, so there a server needs a sign-in. `--allow-anonymous` counts all callers without either as one.

Sign-in works as before when `Host` is kept. The layer passes your clients' access tokens on, so put it only in front of the server they are for.

To try the layer on a laptop in front of a server elsewhere, add `--rewrite-host`, which sends the server its own name as `Host`. Sign-in does not work there if the server has its public address in its config: the client sees another address and refuses.

## Take it out again

Let the load balancer reach the server again (point 1), point it there, then stop the layer with Ctrl-C or SIGTERM.

- **Open streams and running calls** get 2 seconds, then they are cut off. The server may still have run a call that was cut off.
- **Held calls** are gone, because their tokens are only in memory. After a restart, an old token is refused and the client has to ask again. Without the layer, guarded tools run at the first call.
- **On the disk** is the `--dir` folder: `config.toml`, `salt` (used to hash arguments), `sessions` with the recordings, and `index.db` if you ran a report. Delete it when you do not need the recordings.

## What it does not do yet

- **More than one instance.** Run one. Tokens are in the memory of the instance that made them, so another one refuses them. An update that runs old and new side by side counts too.
- **Deleting recordings.** They grow, and VetLayer deletes none, so plan how long you keep them. A file whose last line is a `session_end` can be removed at any time. Recording stops when `sessions` reaches 10 GiB (`max_total_mb` under `[record]`) or the disk has less than 512 MiB free.
- **More than 1,000 recordings at once.** Each session, or caller without one, has its own. (Under 6,100 open files or `max_total_mb = 8`: fewer, at least 100.) When all are open and none idle for 60 seconds, a new client goes unrecorded, and the layer says so. The guard goes on. A later recording counts only that client's held, confirmed and refused calls, as `<lost>` without the tool.
- **Stopping all writes when recording stops.** Requests go on, guarded calls too. With `require_recording = true` under `[guard]`, guarded calls that cannot be recorded are refused.
- **A limit on memory.** 500 POSTs at once with 4 MiB each took about 3 GB in a test.
- **More requests at once.** It takes 500 POSTs and 2,000 other requests, such as open streams. One more gets a 503 with `Retry-After`, and the server does not see it.
- **Large bodies and slow answers.** A request body over 4 MiB gets a 413; `--max-body-mb` changes that. A server that has not begun its answer after 300 seconds is given up with a 504.
- **Slow and idle connections.** The layer does not limit them, and a client that never finishes its request keeps its place. The load balancer must cut these off.
- **Refusals with status 200.** A server that refuses callers with a 200 and an error inside looks as if it accepted them, so they can cause recordings.
- **Other names and places for a call.** The guard looks for the tool's name where MCP puts it. List every name a guarded tool has. A server that also looks for a message inside another value can run a call that the guard did not see.
- **Guarded tools that ask for something while they run.** With a session id this works as before. In the newest version of MCP, a client with forms has its user confirm twice, the second time with the answers shown. One without forms cannot finish: its answers come with the token that is used up.
