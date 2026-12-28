"""The SDK's own clients through the HTTP relay: the bike shop in both styles of the protocol, and
sign-in with both of the SDK's sign-in clients.

For sign-in the layer stands where it is meant to stand: behind a load balancer that has the
public address, in front of the server. The public names are invented; the test's HTTP transport
sends them to ports of this machine, and refuses every other name."""

import asyncio
import contextlib
import json
import secrets
import socket
import threading
import time
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import uvicorn
from http_proxy_support import WAIT, ask, layer, post, server
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.oauth import BrowserAuth
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.routes import create_auth_routes
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata, OAuthToken
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount
from url_servers import BikeshopServer

# The bike shop, with and without the layer


async def visit(url: str, mode: str) -> list[object]:
    """What a client gets for a listing, reads, a write and calls that fail."""
    async with asyncio.timeout(WAIT):
        async with (
            httpx2.AsyncClient(timeout=WAIT) as http,
            Client(streamable_http_client(url, http_client=http), mode=mode) as client,
        ):
            got = [await client.list_tools()]
            for name, arguments in (
                ("get_ticket_by_id", {"ticket_id": 1}),
                ("get_tickets", {"status": "open"}),
                ("post_ticket_comments", {"ticket_id": 1, "comment": "caf\u00e9 \U0001f6b2"}),
                ("get_ticket_by_id", {"ticket_id": 1}),
                ("get_ticket_by_id", {"ticket_id": 99}),
                ("no_such_tool", {}),
            ):
                try:
                    got.append(await client.call_tool(name, arguments))
                except Exception as error:
                    got.append((type(error).__name__, str(error)))
    return [part if isinstance(part, tuple) else part.model_dump(mode="json") for part in got]


@contextlib.contextmanager
def fresh_shop() -> Iterator[BikeshopServer]:
    shop = BikeshopServer().start()
    try:
        yield shop
    finally:
        shop.stop()


@pytest.mark.parametrize(("mode", "in_style"), [("auto", "new"), ("legacy", "old")])
def test_the_sdk_client_gets_the_same_through_the_layer(mode, in_style):
    with fresh_shop() as shop:
        direct = asyncio.run(visit(shop.url, mode))
    with fresh_shop() as shop, layer(shop.url) as port:
        relayed = asyncio.run(visit(f"http://127.0.0.1:{port}/mcp", mode))
        named = [dict(headers).get("mcp-method") for headers in shop.app.requests]
    assert relayed == direct
    assert len(direct) == 7 and "caf" in str(direct[4]), "the write did not reach the shop"
    assert ("tools/call" in named) == (in_style == "new"), "the client spoke the other style"


# A server that does not look at the path


def test_a_message_to_a_well_known_path_runs_no_tool():
    """The SDK's session manager, mounted at `/`, takes a POST to any path for a message."""
    calls = []
    made = shop(calls)
    made.streamable_http_app(transport_security=OPEN, stateless_http=True, json_response=True)
    manager = made.session_manager

    @contextlib.asynccontextmanager
    async def running(app):
        async with manager.run():
            yield

    app = Starlette(routes=[Mount("/", app=manager.handle_request)], lifespan=running)
    call = {"name": "get_ticket", "arguments": {"ticket_id": 7}}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}).encode()
    headers = [
        "Content-Type: application/json",
        "Accept: application/json, text/event-stream",
        "Mcp-Protocol-Version: 2025-11-25",
    ]
    with served(app) as shop_port, layer(f"http://127.0.0.1:{shop_port}/mcp") as port:
        told = []
        for path in ("/.well-known/x", "/mcp"):
            told.append((ask(port, post(path, *headers, body=body)).status, list(calls)))
        assert ask(shop_port, post("/.well-known/x", *headers, body=body)).status == 200
    assert told == [(404, []), (200, [7])]
    assert calls == [7, 7], "the server looks at the path, so this test shows nothing"


# Sign-in

SHOP, SIGN_IN = "mcp.bikeshop.example", "signin.bikeshop.example"
PUBLIC = f"https://{SHOP}/mcp"
ISSUER = f"https://{SIGN_IN}"
METADATA = "/.well-known/oauth-protected-resource/mcp"
OPEN = TransportSecuritySettings(enable_dns_rebinding_protection=False)


@contextlib.contextmanager
def served(app) -> Iterator[int]:
    """An application on a loopback port; it takes `X-Forwarded-Proto` from this machine."""
    listener = socket.create_server(("127.0.0.1", 0))
    config = uvicorn.Config(app, log_level="critical", timeout_graceful_shutdown=1)
    running = uvicorn.Server(config)
    thread = threading.Thread(target=lambda: asyncio.run(running.serve(sockets=[listener])))
    thread.start()
    try:
        yield listener.getsockname()[1]
    finally:
        running.should_exit = True
        thread.join(WAIT)


class SignIn:
    """The provider of a sign-in server that lets everybody in, and the check of its tokens."""

    def __init__(self) -> None:
        self.clients, self.codes, self.tokens = {}, {}, {}

    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def register_client(self, info):
        self.clients[info.client_id] = info

    async def authorize(self, client, params):
        code = secrets.token_urlsafe(24)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + 600,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject="rider-1",
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client, code):
        return self.codes.get(code)

    async def exchange_authorization_code(self, client, code):
        del self.codes[code.code]
        token = secrets.token_urlsafe(24)
        self.tokens[token] = AccessToken(
            token=token,
            client_id=client.client_id,
            scopes=code.scopes,
            expires_at=int(time.time() + 3600),
            resource=code.resource,
            subject=code.subject,
        )
        return OAuthToken(access_token=token, expires_in=3600)

    async def load_refresh_token(self, client, token) -> RefreshToken | None:
        return None

    async def verify_token(self, token):
        return self.tokens.get(token)

    load_access_token = verify_token

    def app(self) -> Starlette:
        settings = AuthSettings(issuer_url=ISSUER, resource_server_url=None)
        registration = ClientRegistrationOptions(enabled=True)
        return Starlette(
            routes=create_auth_routes(
                self, settings.issuer_url, client_registration_options=registration
            )
        )


def shop(calls: list, **options) -> MCPServer:
    made = MCPServer("bikeshop", **options)

    @made.tool()
    def get_ticket(ticket_id: int) -> str:
        """Read one repair ticket."""
        calls.append(ticket_id)
        return f"ticket {ticket_id}"

    return made


def with_its_address(sign_in: SignIn, calls: list):
    """A server that has its public address in its settings."""
    auth = AuthSettings(issuer_url=ISSUER, resource_server_url=PUBLIC, validate_token_resource=True)
    made = shop(calls, token_verifier=sign_in, auth=auth)
    return made.streamable_http_app(transport_security=OPEN)


def from_the_request(sign_in: SignIn, calls: list):
    """A server that builds its public address from `Host` and `X-Forwarded-Proto`."""
    inner = shop(calls).streamable_http_app(transport_security=OPEN)

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return await inner(scope, receive, send)
        headers = dict(scope["headers"])
        base = f"{scope['scheme']}://{headers[b'host'].decode()}"
        if scope["path"] == METADATA:
            told = {"resource": f"{base}/mcp", "authorization_servers": [ISSUER]}
            return await JSONResponse(told)(scope, receive, send)
        token = headers.get(b"authorization", b"").decode().removeprefix("Bearer ")
        found = await sign_in.verify_token(token)
        if found is None or found.resource != f"{base}/mcp":
            asks = {"WWW-Authenticate": f'Bearer resource_metadata="{base}{METADATA}"'}
            refused = JSONResponse({"error": "invalid_token"}, 401, headers=asks)
            return await refused(scope, receive, send)
        return await inner(scope, receive, send)

    return app


def load_balancer(port: int):
    """What `http_proxy_support.server` answers with: each request goes to `port` as it came,
    with the headers a load balancer adds, and the answer comes back byte for byte."""

    def answer(seen, connection) -> None:
        lines = [f"{seen.method} {seen.target} HTTP/1.1"]
        lines += [f"{name}: {value}" for name, value in seen.headers]
        lines += ["X-Forwarded-For: 192.0.2.7", "X-Forwarded-Proto: https"]
        lines += [f"X-Forwarded-Host: {SHOP}", "Connection: close"]
        with socket.create_connection(("127.0.0.1", port), timeout=WAIT) as behind:
            behind.sendall("\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + seen.body)
            while part := behind.recv(65536):
                connection.sendall(part)

    return answer


class Mapped(httpx2.AsyncHTTPTransport):
    """The name lookup of the client, and its TLS: the public names are ports of this machine."""

    def __init__(self, ports: dict[str, int]) -> None:
        super().__init__()
        self.ports = ports

    async def handle_async_request(self, request):
        url = request.url
        if url.host != "127.0.0.1":  # where the client waits for its browser
            port = self.ports.get(url.host)
            if port is None or url.scheme != "https":
                raise httpx2.ConnectError("not a name of this test")
            url = url.copy_with(scheme="http", host="127.0.0.1", port=port)
        # A request of its own, so that the client still sees the address it asked for.
        moved = httpx2.Request(
            request.method,
            url,
            headers=[*request.headers.raw, (b"connection", b"close")],
            stream=request.stream,
            extensions=request.extensions,
        )
        return await super().handle_async_request(moved)


class Store:
    tokens = info = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.info

    async def set_client_info(self, info):
        self.info = info


def client_auth(ports: dict[str, int]) -> OAuthClientProvider:
    returned = {}

    async def open_page(url: str) -> None:
        async with httpx2.AsyncClient(transport=Mapped(ports)) as browser:
            answer = await browser.get(url)
        query = parse_qs(urlsplit(answer.headers["location"]).query)
        returned.update(code=query["code"][0], state=query["state"][0])

    async def come_back() -> AuthorizationCodeResult:
        return AuthorizationCodeResult(**returned)

    about = OAuthClientMetadata(client_name="rider", redirect_uris=["http://127.0.0.1:9/back"])
    return OAuthClientProvider(PUBLIC, about, Store(), open_page, come_back)


def client_oauth(ports: dict[str, int]) -> BrowserAuth:
    pages = set()

    async def open_url(url: str) -> None:
        async def open_page() -> None:
            transport = Mapped(ports)
            async with httpx2.AsyncClient(transport=transport, follow_redirects=True) as browser:
                await browser.get(url)

        page = asyncio.create_task(open_page())
        pages.add(page)
        page.add_done_callback(pages.discard)

    return BrowserAuth(
        "rider",
        open_url=open_url,
        http_client_factory=lambda: httpx2.AsyncClient(transport=Mapped(ports)),
    )


async def signed_in_call(ports: dict[str, int], auth, mode: str) -> str:
    async with asyncio.timeout(WAIT):
        async with (
            httpx2.AsyncClient(transport=Mapped(ports), auth=auth(ports), timeout=WAIT) as http,
            Client(streamable_http_client(PUBLIC, http_client=http), mode=mode) as client,
        ):
            listed = await client.list_tools()
            assert [tool.name for tool in listed.tools] == ["get_ticket"]
            return (await client.call_tool("get_ticket", {"ticket_id": 1})).content[0].text


@pytest.mark.parametrize("mode", ["auto", "legacy"])
@pytest.mark.parametrize("auth", [client_auth, client_oauth])
@pytest.mark.parametrize("make", [with_its_address, from_the_request])
def test_sign_in_works_through_the_layer_behind_a_load_balancer(make, auth, mode):
    sign_in, calls = SignIn(), []
    with (
        served(sign_in.app()) as pages,
        served(make(sign_in, calls)) as shop_port,
        layer(f"http://127.0.0.1:{shop_port}/mcp", listen="0.0.0.0:0") as port,
        server(load_balancer(port)) as balancer,
    ):
        ports = {SHOP: balancer.port, SIGN_IN: pages}
        assert asyncio.run(signed_in_call(ports, auth, mode)) == "ticket 1"
        paths = {seen.target for seen in balancer.requests}
        carried = [seen for seen in balancer.requests if seen.all("authorization")]
    assert calls == [1]
    assert {"/mcp", METADATA} <= paths, "the client did not ask for the metadata"
    assert carried and len(sign_in.tokens) == 1
