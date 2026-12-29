# In front of an MCP server over HTTP

The HTTP form of `vetlayer proxy` is not released yet and may change.

This page puts VetLayer in front of a small example server on your own machine, then says what changes in front of a real one.

## What you get

```
client -> load balancer -> VetLayer -> your MCP server
```

VetLayer is a proxy here; this page calls it the layer. It does two things:

- **Guard:** it holds each call of a tool you list, and passes it on only when the call comes a second time with a confirmation token made for exactly that call.
- **Recording:** it writes which tools were called and what the guard decided to a file on your machine, without argument values unless you name them in the config.

Calls of tools you do not list are not held.

## Try it

You need macOS or Linux, `git` and [`uv`](https://docs.astral.sh/uv/). Release 0.1.0 does not have the HTTP form, so run it from a clone:

```sh
git clone https://github.com/vetlayer/vetlayer
cd vetlayer
uv sync
```

Open three terminals in that folder.

**Terminal 1: the server.** It is an invented bike shop with nine tools and no sign-in. Its data is made up and kept in memory. Leave it running.

```sh
uv run python examples/bikeshop/server.py --http 9101
```

**Terminal 2: the layer.** Its folder holds the config, and later the recordings. The config guards one tool:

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

With `--require-guard` the layer does not start when the config lists no tool.

**Terminal 3: a client.** This script uses the MCP Python SDK, which `uv sync` has installed:

```sh
cat > tryout/client.py <<'EOF'
import asyncio
import re

from mcp import Client


async def main():
    # "legacy" gives the client a session id. The guard needs one, or a sign-in, to know who asks.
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

First it asks to delete ticket 3. The server does not get that call. The layer answers with a proposal and a token:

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

The next call shows that ticket 3 is still there. Then the client sends the same delete with the token, and the ticket is gone:

```
--- delete_ticket
{"deleted": 3}

--- get_ticket_by_id
Error executing tool get_ticket_by_id: Ticket 3 not found
```

The server never sees the token. With another ticket number the token is refused, and it is used up.

This script says yes by itself. A real agent should show the proposal to its user first, but VetLayer cannot make it do so. A client that can show forms (protocol 2026-07-28) gets a form for its user in place of the token.

Now look at the same calls in the recording:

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

The recording itself is in `tryout/sessions`, one JSON object on each line.

To clean up, press Ctrl-C in terminals 1 and 2, then:

```sh
rm -r tryout
```

## In front of your own server

Run the layer on the same machine as the server. Make a folder `vetlayer-data` with a `config.toml` that lists your own tools, then start the layer with your server's address and your public name:

```sh
uv run vetlayer proxy --upstream-url http://127.0.0.1:9101/mcp --listen 127.0.0.1:9102 --allow-host mcp.example.com --dir vetlayer-data --require-guard
```

When a client has listed the tools and a name in your config is not among them, the layer prints a line about it.

Use plain HTTP between the layer and the server: each request gets a connection of its own, so with TLS each one pays for a handshake. On a laptop the layer added about 1.4 ms to a request, and TLS to the server 1.0 to 1.7 ms more.

Then check these points:

1. **Nobody can reach the server around the layer.** Let the server listen on `127.0.0.1`, or close its port to everyone else. A server that can be reached directly has no guard.
2. **The load balancer sends everything to the layer.** The path stays the same. The layer relays the path of your MCP address and `/.well-known/`, and answers 404 to the rest. If your server has sign-in pages of its own, send exactly those paths, such as `/authorize` and `/token`, straight to the server. Do not do it the other way around, with only `/mcp` going to the layer: a server made with the MCP Python SDK reads `/%6dcp` as `/mcp`, and a call sent there would miss the guard.
3. **The load balancer keeps `Host`.** The layer passes `Host` and `X-Forwarded-*` on as they came.
4. **The layer accepts your name.** On `127.0.0.1` it takes only local names in `Host`, so `--allow-host` names yours. If browsers call your server from a web page, add `--allow-origin https://app.example.com` too. If the load balancer is on another machine, give `--listen` an IP address that it can reach. The layer then checks neither of the two, so leave `--allow-host` out, and anyone who can reach that port can reach the server. The layer has no TLS of its own.
5. **The server accepts your name.** A server made with the MCP Python SDK that listens on `127.0.0.1` answers other names with a 421, unless its `transport_security` setting allows them. A server that trusts `X-Forwarded-*` only from the load balancer now has to trust the layer's address.
6. **The guard can tell callers apart.** It goes by the `Authorization` header, or else by the session id. Without either, a guarded call is refused. `--allow-anonymous` counts all such callers as one, so each can confirm what another was asked.

Sign-in works as before when `Host` is kept: it stays between the client and the server. It does not work on a laptop in front of a server that has its public address in its config, because the client sees another address and refuses. For a server elsewhere, a try on a laptop also needs `--rewrite-host`, so that the server gets its own name. Put the layer only in front of the server that your clients' tokens are for: it passes them on.

## Take it out again

Point the load balancer back at the server, then stop the layer with Ctrl-C or SIGTERM.

- **Open streams and running calls** get 2 seconds, then they are cut off. The server may still have run a call that was cut off.
- **Held calls** are gone, because their tokens are only in memory. After a restart, a call with an old token is refused and has to be asked for again. Without the layer, guarded tools run at the first call.
- **On the disk** is the folder you gave with `--dir`: `config.toml`, `salt` (used to hash arguments), `sessions` with the recordings, and `index.db` if you ran a report. Delete the folder when you do not need the recordings.

## What it does not do yet

- **More than one instance.** Run one. Tokens are in the memory of the instance that made them, so a confirmation that reaches another one is refused. This also happens during a rolling update.
- **Deleting recordings.** They grow, and VetLayer deletes none, so plan how long you keep them. Files of recordings that have ended can be removed at any time. Recording stops when `sessions` reaches 10 GiB (`max_total_mb` under `[record]`) or the disk has less than 512 MiB free.
- **Stopping writes when recording stops.** Requests go on, and so do confirmed calls of guarded tools.
- **A limit on memory.** 500 POSTs at once with 4 MiB each took 2.6 GB in a test.
- **More requests at once.** It takes 500 POSTs and 2,000 other requests, such as open streams. One more gets a 503 with `Retry-After`, and the server does not see it.
- **Large bodies and slow answers.** A request body over 4 MiB gets a 413; `--max-body-mb` changes that. A server that has not begun its answer after 300 seconds is given up with a 504.
- **Slow and idle connections.** The layer does not count connections, and a client that never finishes its request keeps its place. Cutting these off is the work of the load balancer.
- **Seeing through a 200.** A server that refuses callers with a 200 and an error inside looks as if it accepted them, so they can cause recordings.
- **Reading a message as every server might.** The guard goes by the tool's exact name, in the place where MCP puts it. List every name a guarded tool has. A server that also looks for a message inside another value can run a call that the guard did not see.
- **Tools that ask the user something themselves.** With a form, the user confirms such a guarded call twice, the second time with the answers shown. With a token the call does not finish: the answers come with the token that is used up, and are refused.
