"""Loopback servers for the streamable HTTP tests.

Every server binds `127.0.0.1` on a port the operating system picks. Nothing here is
reachable from outside the machine, and nothing talks to any other host.
"""

import asyncio
import importlib.util
import json
import socket
import struct
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import uvicorn

BIKESHOP = Path(__file__).resolve().parent.parent / "examples" / "bikeshop" / "server.py"

# What a failing server echoes back into a body, a reason phrase or a JSON-RPC error.
REFLECTED = "reflected-by-the-server"

# Text a server puts in a notification the client rejects; the SDK logs such text.
NOTIFIED = "notified-by-the-server"


# A read that is not about the timeout gets this much, so a slow machine never decides its outcome.
# A child process that imports the SDK can take over half a minute to start on a loaded machine.
GENEROUS_TIMEOUT_S = 120


@contextmanager
def closed_port() -> Iterator[int]:
    """A loopback port that was free a moment ago. The socket is closed before the port is
    yielded, so nothing listens on it and a connection to it is refused at once. Another
    process could claim the port in the meantime; the window is small."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    yield port


class RawReply:
    """A loopback socket that reads a request, writes `reply` verbatim and closes cleanly.

    `attempts` counts the connections it accepted. It speaks no HTTP of its own, so `reply`
    can be anything a confused port might send.
    """

    def __init__(self, reply: bytes) -> None:
        self.reply = reply
        self.attempts = 0
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(16)
        self._listener.settimeout(0.05)
        self.port = self._listener.getsockname()[1]
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _serve(self) -> None:
        while not self._stopped.is_set():
            try:
                conn, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.attempts += 1
            with conn:
                conn.settimeout(2)
                try:
                    conn.recv(65536)
                    conn.sendall(self.reply)
                    # Reading to the end of the client's side before closing keeps unread
                    # request bytes from turning the close into a reset.
                    conn.shutdown(socket.SHUT_WR)
                    while conn.recv(65536):
                        pass
                except OSError:
                    pass

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join(5)
        self._listener.close()


@contextmanager
def raw_reply_server(reply: bytes) -> Iterator[RawReply]:
    server = RawReply(reply)
    server._thread.start()
    try:
        yield server
    finally:
        server.stop()


NOT_HTTP = b"SSH-2.0-OpenSSH_9.0\r\n"
BAD_HEADER_LINE = b"HTTP/1.1 200 OK\r\nBad Header Line\r\n\r\n"


class _QuietServer(ThreadingHTTPServer):
    """Does not print a traceback when a client drops the connection mid-request."""

    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        return


class Stub:
    """A stdlib HTTP server in a thread. `requests` logs every request it received.

    `mode` picks the behaviour: an HTTP status ("401", "403", "404", "500"), "redirect",
    "html", "bad-json", "hang", "reset" (accept the request, then reset the connection without
    answering), "close" (accept the request, then close the connection cleanly without answering),
    or a JSON-RPC speaking mode ("rpc-error", "invalid-result",
    "endless", "notify"), or "tools": a server that answers every tools/list with the one page
    of tool definitions in `tools` (wire-shaped dicts). Error bodies, reason phrases and
    JSON-RPC error text all reflect the request's headers and target.

    "list-401" and "list-403" answer the handshake and refuse tools/list with that status.
    "pages" answers tools/list with `page_size` tools and always a next cursor. "raw" answers
    tools/list with `raw_body(msg_id)` framed as `framing` ("length", "chunked", "close",
    "chunked-stall", "declared-stall" or "drip") under `content_type`, with a
    `Content-Encoding` of `content_encoding` when that is set. `methods` logs the
    JSON-RPC method of every request.
    """

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.requests: list[tuple[str, str, list[tuple[str, str]]]] = []
        self.tools: list[dict] = []
        self.server_name = "stub"
        self.methods: list[str] = []
        self.page_size = 1
        self.raw_body = lambda msg_id: b""
        self.framing = "length"
        self.content_type = "application/json"
        self.declared_length = 0
        self.content_encoding = ""
        self.discover_status: int | None = None
        self.discover_result: dict | None = None
        self.initialize_mode = "ok"
        self.get_status = 405
        self.delete_status = 405
        self.hang_list = False
        self.reset_list = False
        self.sessions = False
        self.sent_sizes: list[int] = []
        self.page_pad = 0
        self.page_count: int | None = None
        self._release = threading.Event()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                return

            def _body(self) -> bytes:
                length = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(length) if length else b""

            def _reflection(self) -> str:
                headers = "; ".join(f"{k}={v}" for k, v in self.headers.items())
                return f"{REFLECTED} {self.command} {self.path} {headers}"

            def _send(
                self,
                status: int,
                body: bytes,
                content_type: str,
                reason: str | None = None,
                extra: tuple[tuple[str, str], ...] = (),
            ):
                stub.sent_sizes.append(len(body))
                self.send_response(status, reason)
                for name, value in extra:
                    self.send_header(name, value)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _reply_json(self, payload: dict, status: int = 200, extra=()) -> None:
                self._send(status, json.dumps(payload).encode(), "application/json", extra=extra)

            def _handle(self) -> None:
                body = self._body()
                stub.requests.append((self.command, self.path, list(self.headers.items())))
                mode = stub.mode
                if mode in {"401", "403", "404", "500"}:
                    reflection = self._reflection()
                    self._send(int(mode), reflection.encode(), "text/plain", reason=reflection[:80])
                elif mode == "redirect":
                    self.send_response(307)
                    self.send_header("Location", f"http://other.invalid/{REFLECTED}-location")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif mode == "html":
                    self._send(200, b"<html><body>hello</body></html>", "text/html")
                elif mode == "bad-json":
                    self._send(200, b"{not json", "application/json")
                elif mode == "hang":
                    stub._release.wait()
                elif mode in ("reset", "close"):
                    if mode == "reset":
                        linger = struct.pack("ii", 1, 0)
                        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
                    self.close_connection = True
                    self.connection.close()
                else:
                    self._rpc(body)

            def _rpc(self, body: bytes) -> None:
                if self.command == "GET":
                    self._send(stub.get_status, b"", "text/plain")
                    return
                if self.command != "POST":
                    self._send(stub.delete_status, b"", "text/plain")
                    return
                message = json.loads(body)
                method, msg_id = message.get("method"), message.get("id")
                stub.methods.append(str(method))
                if method == "server/discover" and stub.discover_result is not None:
                    reply = {"jsonrpc": "2.0", "id": msg_id, "result": stub.discover_result}
                    self._reply_json(reply)
                elif method == "server/discover" and stub.discover_status is not None:
                    self._send(stub.discover_status, b"", "text/plain")
                elif msg_id is None:
                    self._send(202, b"", "text/plain")
                elif method == "initialize" and stub.initialize_mode == "hang":
                    stub._release.wait()
                elif method == "initialize" and stub.initialize_mode != "ok":
                    self._send(int(stub.initialize_mode), b"", "text/plain")
                elif method == "initialize":
                    session = (("Mcp-Session-Id", "stub-session"),) if stub.sessions else ()
                    self._reply_json(
                        {
                            "jsonrpc": "2.0",
                            "id": msg_id,
                            "result": {
                                "protocolVersion": message["params"]["protocolVersion"],
                                "capabilities": {"tools": {}},
                                "serverInfo": {"name": stub.server_name, "version": "1"},
                            },
                        },
                        extra=session,
                    )
                elif method == "tools/list":
                    self._tools_list(msg_id, message)
                else:
                    error = {"code": -32601, "message": "Method not found"}
                    self._reply_json({"jsonrpc": "2.0", "id": msg_id, "error": error})

            def _send_raw(self, msg_id) -> None:
                body = stub.raw_body(msg_id)
                framing = stub.framing
                try:
                    if framing == "length" and stub.content_encoding:
                        self.send_response(200)
                        self.send_header("Content-Type", stub.content_type)
                        self.send_header("Content-Encoding", stub.content_encoding)
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    elif framing == "length":
                        self._send(200, body, stub.content_type)
                    elif framing == "declared-stall":
                        self.send_response(200)
                        self.send_header("Content-Type", stub.content_type)
                        self.send_header("Content-Length", str(stub.declared_length))
                        self.end_headers()
                        self.wfile.flush()
                        stub._release.wait()
                    elif framing == "close":
                        self.send_response(200)
                        self.send_header("Content-Type", stub.content_type)
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(body)
                        self.close_connection = True
                    else:
                        self.send_response(200)
                        self.send_header("Content-Type", stub.content_type)
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        if framing == "drip":
                            while not stub._release.wait(0.01):
                                self._chunk(b": drip\n")
                            return
                        for start in range(0, len(body), 1024):
                            self._chunk(body[start : start + 1024])
                        if framing == "chunked-stall":
                            self.wfile.flush()
                            stub._release.wait()
                        else:
                            self.wfile.write(b"0\r\n\r\n")
                except OSError:
                    self.close_connection = True

            def _chunk(self, data: bytes) -> None:
                self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

            def _tools_list(self, msg_id, message) -> None:
                if stub.hang_list:
                    stub._release.wait()
                    return
                if stub.reset_list:
                    linger = struct.pack("ii", 1, 0)
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
                    self.close_connection = True
                    self.connection.close()
                    return
                if stub.mode in ("list-401", "list-403"):
                    status = int(stub.mode[-3:])
                    self._send(status, self._reflection().encode(), "text/plain")
                    return
                if stub.mode == "raw":
                    self._send_raw(msg_id)
                    return
                if stub.mode == "rpc-error":
                    error = {"code": -32603, "message": self._reflection()}
                    self._reply_json({"jsonrpc": "2.0", "id": msg_id, "error": error})
                    return
                if stub.mode == "notify":
                    self._notify_then_reply(msg_id)
                    return
                if stub.mode == "tools":
                    result = {"tools": stub.tools}
                elif stub.mode == "pages":
                    page = int((message.get("params") or {}).get("cursor") or 0)
                    result = {
                        "tools": [
                            {
                                "name": f"t{page}_{n}",
                                "description": "x" * stub.page_pad,
                                "inputSchema": {"type": "object"},
                            }
                            for n in range(stub.page_size)
                        ],
                        "nextCursor": str(page + 1),
                    }
                    if stub.page_count is not None and page + 1 >= stub.page_count:
                        del result["nextCursor"]
                elif stub.mode == "invalid-result":
                    result = {"tools": [{"name": "t0", "description": self._reflection()}]}
                else:
                    page = int((message.get("params") or {}).get("cursor") or 0)
                    result = {
                        "tools": [{"name": f"t{page}", "inputSchema": {"type": "object"}}],
                        "nextCursor": str(page + 1),
                    }
                if stub.discover_result is not None:
                    result = {
                        "ttlMs": 0,
                        "cacheScope": "private",
                        "resultType": "complete",
                    } | result
                self._reply_json({"jsonrpc": "2.0", "id": msg_id, "result": result})

            def _notify_then_reply(self, msg_id) -> None:
                """An SSE reply: one invalid notification, then a valid result."""
                notification = {
                    "jsonrpc": "2.0",
                    "method": "notifications/message",
                    "params": {"level": NOTIFIED, "data": "x"},
                }
                result = {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {"tools": [{"name": "t0", "inputSchema": {"type": "object"}}]},
                }
                body = "".join(f"data: {json.dumps(m)}\n\n" for m in (notification, result))
                self._send(200, body.encode(), "text/event-stream")

            do_GET = do_POST = do_DELETE = do_PUT = _handle

        self._server = _QuietServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        # The stdlib default poll is 0.5 s, which every stop() would wait out.
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "Stub":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)


@contextmanager
def stub_server(mode: str) -> Iterator[Stub]:
    stub = Stub(mode).start()
    try:
        yield stub
    finally:
        stub.stop()


class RecordingApp:
    """ASGI middleware that logs the headers of every HTTP request."""

    def __init__(self, app) -> None:
        self.app = app
        self.requests: list[list[tuple[str, str]]] = []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.requests.append(
                [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope["headers"]]
            )
        await self.app(scope, receive, send)


class BikeshopServer:
    """The invented bike shop served over streamable HTTP on a free loopback port."""

    def __init__(self) -> None:
        spec = importlib.util.spec_from_file_location("bikeshop_server_for_tests", BIKESHOP)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.app = RecordingApp(module.mcp.streamable_http_app())
        config = uvicorn.Config(
            self.app, host="127.0.0.1", port=0, log_level="critical", lifespan="on"
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=lambda: asyncio.run(self._server.serve()), daemon=True
        )
        self.port = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def start(self) -> "BikeshopServer":
        self._thread.start()
        deadline = threading.Event()
        for _ in range(500):
            if self._server.started:
                break
            deadline.wait(0.02)
        assert self._server.started, "the bike shop server did not start"
        self.port = self._server.servers[0].sockets[0].getsockname()[1]
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(10)
