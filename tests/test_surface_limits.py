"""A server cannot make a read run without bound: response bytes and tool counts are capped.

Every server here is a loopback stub; limits are passed small so no test moves megabytes.
"""

import gzip
import json
import time

import pytest
from url_servers import GENEROUS_TIMEOUT_S, stub_server

import vetlayer.surface as surface_module
from vetlayer.surface import MAX_RESPONSE_BYTES, MAX_TOOLS, SurfaceError, load_url, read_url

MIB = 1024 * 1024


def reply(msg_id, pad: int) -> bytes:
    tool = {"name": "t0", "description": "x" * pad, "inputSchema": {"type": "object"}}
    payload = {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": [tool]}}
    return json.dumps(payload).encode()


def sized(size: int):
    """A tools/list body generator whose output is exactly `size` bytes."""
    return lambda msg_id: reply(msg_id, size - len(reply(msg_id, 0)))


def comments(size: int):
    return lambda msg_id: b": padding\n" * (size // 10)


def raw_stub(stack, body, *, framing="length", content_type="application/json"):
    stub = stack.enter_context(stub_server("raw"))
    stub.raw_body = body
    stub.framing = framing
    stub.content_type = content_type
    return stub


@pytest.fixture
def stack():
    from contextlib import ExitStack

    with ExitStack() as opened:
        yield opened


def read(stub, limit, timeout_s=GENEROUS_TIMEOUT_S):
    import anyio

    async def go():
        return await read_url(f"{stub.origin}/mcp", timeout_s=timeout_s, max_response_bytes=limit)

    return anyio.run(go)


def test_the_limits_are_the_documented_numbers():
    assert MAX_TOOLS == 2000
    assert MAX_RESPONSE_BYTES == 16 * MIB


# --- response bytes ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("framing", "content_type"),
    [
        ("length", "application/json"),
        ("chunked", "application/json"),
        ("close", "application/json"),
        ("chunked", "text/event-stream"),
        ("close", "text/event-stream"),
    ],
)
def test_a_body_over_the_limit_is_refused_however_it_is_framed(stack, framing, content_type):
    body = sized(6000) if content_type == "application/json" else comments(6000)
    stub = raw_stub(stack, body, framing=framing, content_type=content_type)
    with pytest.raises(SurfaceError) as caught:
        read(stub, 2000)
    assert caught.value.kind == "error"
    assert "MiB" in str(caught.value)
    assert "127.0.0.1" in str(caught.value)


def test_the_message_names_the_limit_in_mib(stack):
    stub = raw_stub(stack, sized(MIB + 1))
    with pytest.raises(SurfaceError) as caught:
        read(stub, MIB)
    assert str(caught.value) == (
        f"{stub.origin} sent a response larger than 1 MiB; vetlayer reads at most 1 MiB."
    )


@pytest.mark.parametrize("framing", ["length", "chunked", "close"])
def test_a_body_exactly_at_the_limit_passes_and_one_more_byte_does_not(stack, framing):
    stub = raw_stub(stack, sized(3000), framing=framing)
    assert [tool.name for tool in read(stub, 3000).tools] == ["t0"]
    with pytest.raises(SurfaceError):
        read(stub, 2999)


def test_a_stream_that_stalls_after_the_limit_is_cut_off_at_once(stack):
    stub = raw_stub(stack, sized(50_000), framing="chunked-stall")
    started = time.monotonic()
    with pytest.raises(SurfaceError) as caught:
        read(stub, 5000, timeout_s=GENEROUS_TIMEOUT_S)
    assert time.monotonic() - started < GENEROUS_TIMEOUT_S / 3
    assert "MiB" in str(caught.value)


def test_a_declared_length_over_the_default_limit_is_refused_before_any_body(stack):
    stub = raw_stub(stack, lambda msg_id: b"", framing="declared-stall")
    stub.declared_length = MAX_RESPONSE_BYTES + 1
    started = time.monotonic()
    with pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert time.monotonic() - started < GENEROUS_TIMEOUT_S / 3
    assert "16 MiB" in str(caught.value)


def test_an_endless_slow_stream_is_still_ended_by_the_timeout(stack):
    stub = raw_stub(stack, lambda msg_id: b"", framing="drip", content_type="text/event-stream")
    with pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=0.3)
    assert caught.value.kind == "unreachable"


def test_a_compressed_reply_is_refused_and_none_is_asked_for(stack):
    stub = raw_stub(stack, lambda msg_id: gzip.compress(reply(msg_id, 10)))
    stub.content_encoding = "gzip"
    with pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "error"
    assert "compressed" in str(caught.value)
    asked = [dict(headers).get("Accept-Encoding") for _, _, headers in stub.requests]
    assert asked and set(asked) == {"identity"}


def test_a_caller_supplied_accept_encoding_does_not_reopen_compression(stack):
    stub = raw_stub(stack, sized(500))
    load_url(f"{stub.origin}/mcp", headers=[("Accept-Encoding", "gzip")])
    assert {dict(h).get("Accept-Encoding") for _, _, h in stub.requests} == {"identity"}


# --- tool counts -------------------------------------------------------------------------


def test_a_surface_of_exactly_the_tool_limit_passes():
    with stub_server("tools") as stub:
        stub.tools = [
            {"name": f"t{n}", "inputSchema": {"type": "object"}} for n in range(MAX_TOOLS)
        ]
        assert len(load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S).tools) == MAX_TOOLS


def test_one_tool_over_the_limit_is_refused():
    with stub_server("tools") as stub:
        stub.tools = [
            {"name": f"t{n}", "inputSchema": {"type": "object"}} for n in range(MAX_TOOLS + 1)
        ]
        with pytest.raises(SurfaceError) as caught:
            load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "error"
    assert (
        str(caught.value) == "The server listed more than 2000 tools; vetlayer reads at most 2000."
    )


def test_pages_stop_being_fetched_once_the_total_passes_the_limit():
    with stub_server("pages") as stub:
        stub.page_size = 1000
        with pytest.raises(SurfaceError) as caught:
            load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
        assert stub.methods.count("tools/list") == 3
    assert "2000 tools" in str(caught.value)


def test_the_tool_limit_is_read_when_a_surface_is_listed(monkeypatch):
    monkeypatch.setattr(surface_module, "MAX_TOOLS", 4)
    with stub_server("pages") as stub:
        stub.page_size = 2
        with pytest.raises(SurfaceError) as caught:
            load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
        assert stub.methods.count("tools/list") == 3
    assert "more than 4 tools" in str(caught.value)
