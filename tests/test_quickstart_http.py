"""`docs/quickstart-http.md`: its commands are taken from the page and run, and what it says is
held against the code.

The commands run as they stand but for two things. The two ports of the page are replaced by free
ones, and `uv` uses the environment of these tests, without a lookup on the network. The one block
that is not run is the one that needs the network: the clone and its packages.
"""

import asyncio
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest
from http_guard_support import FORMS, NEW, call, reply, rig, send, state_of, text_of, with_answer
from http_guard_support import JSON as JSON_TYPE
from http_proxy_support import OK, WAIT, always, ask, layer, post, request, server
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientMetadata
from test_bikeshop import listens
from test_proxy_http_clients import (
    OPEN,
    SHOP,
    SIGN_IN,
    Mapped,
    SignIn,
    Store,
    served,
    shop,
    with_its_address,
)
from test_readme_install import README, link_targets

from vetlayer import config
from vetlayer.guard import REFUSALS
from vetlayer.proxy import http, http_trail

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "quickstart-http.md").read_text(encoding="utf-8")
WORDS = " ".join(PAGE.split())
BLOCKS = re.findall(r"^```([a-z]*)\n(.*?)^```$", PAGE, re.M | re.S)
SHELL = [text for kind, text in BLOCKS if kind == "sh"]
SHOWN = [text for kind, text in BLOCKS if kind == ""]
SETUP, SERVER, CONFIG, LAYER, CLIENT, RUN, REPORT, CLEAN, OWN = SHELL
PICTURE, LISTENING, HELD, GONE, NINE = SHOWN
SERVER_PORT, LAYER_PORT = "9101", "9102"  # of the page
NAME = "mcp.example.com"
MIB = 1024 * 1024


# --- the page itself ------------------------------------------------------------------------------


def test_the_first_line_says_that_it_is_not_released():
    after_the_title = PAGE.splitlines()[2]
    assert after_the_title == (
        "The HTTP form of `vetlayer proxy` is not released yet and may change."
    )


def test_the_sections_and_their_order():
    assert re.findall(r"^## (.*)$", PAGE, re.M) == [
        "What you get",
        "Try it",
        "One held write",
        "In front of your own server",
        "Take it out again",
        "What it does not do yet",
    ]
    limits = PAGE.split("## What it does not do yet\n\n")[1]
    assert limits.startswith("- **More than one instance.**")


def test_it_takes_less_than_ten_minutes_to_read():
    assert len(WORDS.split()) / 200 < 10


def test_the_readme_does_not_link_to_it():
    assert [target for target in link_targets(README) if "quickstart" in target.lower()] == []


def test_every_block_is_a_command_or_an_output_and_only_two_ports_are_named():
    assert {kind for kind, _ in BLOCKS} == {"sh", ""}
    assert PAGE.count("```") == 2 * len(BLOCKS)
    named = re.findall(r"(?:127\.0\.0\.1:|--http |on port )(\d+)", PAGE)
    assert set(named) == {SERVER_PORT, LAYER_PORT}


def test_the_block_that_is_not_run_is_the_clone_and_nothing_more():
    assert SETUP == ("git clone https://github.com/vetlayer/vetlayer\ncd vetlayer\nuv sync\n")


# --- its commands ---------------------------------------------------------------------------------


def two_free_ports() -> list[int]:
    """Two ports that were free a moment ago, and are not the same."""
    with socket.socket() as first, socket.socket() as second:
        for one in (first, second):
            one.bind(("127.0.0.1", 0))
        return [one.getsockname()[1] for one in (first, second)]


class Place:
    """A folder that has of the clone only what the page uses, and the ports for one run."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        shop_of_the_page = folder / "examples" / "bikeshop"
        shop_of_the_page.mkdir(parents=True)
        shutil.copy(ROOT / "examples" / "bikeshop" / "server.py", shop_of_the_page)
        self.ports = dict(zip((SERVER_PORT, LAYER_PORT), two_free_ports(), strict=True))
        self.env = {
            **os.environ,
            "UV_PROJECT": str(ROOT),
            "UV_PROJECT_ENVIRONMENT": sys.prefix,
            "UV_NO_SYNC": "1",
            "UV_OFFLINE": "1",
        }

    def here(self, text: str) -> str:
        """The text with the ports of this run; in one pass, for a free port can be `59102`."""
        return re.sub(rf"\b(?:{'|'.join(self.ports)})\b", lambda m: str(self.ports[m[0]]), text)

    def run(self, block: str) -> str:
        """What a block prints; it has to end with 0."""
        done = subprocess.run(
            ["bash", "-c", self.here(block)],
            cwd=self.folder,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=WAIT,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    @contextmanager
    def running(self, block: str, port: str):
        """A block that keeps running, in a terminal of its own: once it listens on the `port` of
        the page, it is there until the block ends, then it gets a Ctrl-C and has to end."""
        log = self.folder / f"terminal-{port}"
        with log.open("wb") as printed:
            process = subprocess.Popen(
                ["bash", "-c", self.here(block)],
                cwd=self.folder,
                env=self.env,
                stdin=subprocess.DEVNULL,
                stdout=printed,
                stderr=printed,
                start_new_session=True,
            )
        try:
            wait_until(lambda: listens(self.ports[port]) or process.poll() is not None)
            assert process.poll() is None, log.read_text()
            yield log
            os.killpg(process.pid, signal.SIGINT)  # what a terminal does at Ctrl-C
            process.wait(WAIT)
            assert not listens(self.ports[port])
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(WAIT)


def wait_until(holds) -> None:
    deadline = time.monotonic() + WAIT
    while not holds():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def files_in(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


@pytest.fixture(scope="module")
def followed(tmp_path_factory):
    """What each step printed and left, for the page followed from its first command to its last."""
    place = Place(tmp_path_factory.mktemp("clone"))
    tryout = place.folder / "tryout"
    before = files_in(place.folder)
    got = {}
    with place.running(SERVER, SERVER_PORT):
        assert place.run(CONFIG) == ""
        with place.running(LAYER, LAYER_PORT) as log:
            assert place.run(CLIENT) == ""
            got["client"] = place.run(RUN)
            # The recording is written beside the traffic; a reader is slower than this test.
            wait_until(lambda: "session_end" in recorded(tryout))
            got["report"] = place.run(REPORT)
        got["layer"] = log.read_text()
    got["recorded"] = recorded(tryout)
    got["left"] = files_in(tryout)
    assert place.run(CLEAN) == ""
    got["after"] = {name for name in files_in(place.folder) if not name.startswith("terminal-")}
    got["before"], got["place"] = before, place
    return got


def recorded(folder: Path) -> str:
    return "".join(path.read_text() for path in (folder / "sessions").glob("*.jsonl"))


def test_the_layer_prints_the_one_line_of_the_page(followed):
    assert followed["layer"] == followed["place"].here(LISTENING)


def test_the_client_prints_what_the_page_shows(followed):
    printed = followed["client"]
    token = re.search(r"^Confirmation token: (\S+)$", printed, re.M)[1]
    held, still_there, gone = re.fullmatch(
        r"(--- delete.*?)\n(--- get.*?)\n(--- delete.*)", printed, re.S
    ).groups()
    assert held == HELD.replace("Zk3v...", token) and "Zk3v..." in HELD
    assert json.loads(still_there.partition("\n")[2])["id"] == 3
    assert gone == GONE + "\n"


def test_the_report_and_the_recording_say_the_same(followed):
    section = followed["report"].split("\n9. The guard\n")[1]
    assert NINE in section
    assert "<unlisted>" not in followed["report"] and "lost" not in section
    lines = [json.loads(line) for line in followed["recorded"].splitlines()]
    decided = [
        (line["tool"], line["guard"]) for line in lines if line.get("tool") and "guard" in line
    ]
    assert decided == [("delete_ticket", "held"), ("delete_ticket", "confirmed")]
    assert {line["args"].get("ticket_id") for line in lines if "args" in line} == {
        "<redacted:number>"
    }


def test_what_is_left_on_the_disk_is_what_the_page_names(followed):
    assert followed["left"] - {"client.py"} == {"config.toml", "salt", "sessions", "index.db"}
    listed = "`config.toml`, `salt` (used to hash arguments), `sessions` with the recordings, and"
    assert f"{listed} `index.db` if you ran a report" in WORDS
    assert followed["after"] == followed["before"]


def test_the_command_for_the_own_server_takes_the_public_name(tmp_path):
    place = Place(tmp_path)
    assert f"--allow-host {NAME}" in OWN
    refused = subprocess.run(
        ["bash", "-c", place.here(OWN)],
        cwd=tmp_path,
        env=place.env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=WAIT,
    )
    assert refused.returncode == 2, "the page says that the folder and its config come first"
    (tmp_path / "vetlayer-data").mkdir()
    (tmp_path / "vetlayer-data" / "config.toml").write_text('[guard]\ntools = ["delete_ticket"]\n')
    origin = re.search(r"`--allow-origin (\S+)`", PAGE)[1]
    port = place.ports[LAYER_PORT]
    with server(always(OK)) as upstream:
        place.ports[SERVER_PORT] = upstream.port
        with place.running(OWN, LAYER_PORT):
            assert ask(port, request("GET", "/mcp", host=NAME)).status == 200
            assert upstream.requests[-1].all("host") == [NAME]
            assert ask(port, request("GET", "/mcp", host="other.example.com")).status == 403
            web = request("GET", "/mcp", f"Origin: {origin}", host=NAME)
            assert ask(port, web).status == 403
        with place.running(f"{OWN.strip()} --allow-origin {origin}\n", LAYER_PORT):
            assert ask(port, web).status == 200


# --- what it says ---------------------------------------------------------------------------------


def test_the_numbers_are_those_of_the_code():
    limits = http.Limits()
    assert f"lasts {config.DEFAULT_EXPIRES_S} seconds" in WORDS
    assert f"get {limits.shutdown} seconds, then they are cut off" in WORDS
    assert f"It takes {limits.posts} POSTs and {limits.others:,} other requests" in WORDS
    assert f"{limits.posts} POSTs at once with {limits.body // MIB} MiB each took" in WORDS
    assert f"A request body over {limits.body // MIB} MiB gets a 413" in WORDS
    assert f"after {limits.first_byte:.0f} seconds is given up with a 504" in WORDS
    assert f"`sessions` reaches {config.DEFAULT_MAX_TOTAL_BYTES // MIB // 1024} GiB" in WORDS
    assert f"the disk has less than {http_trail.MIN_FREE // MIB} MiB free" in WORDS


def test_the_sentences_of_the_layer_that_the_page_leans_on():
    assert http._own_headers(503, close=True).count((b"retry-after", b"5")) == 1
    assert "VetLayer deletes no recording" in http.DIAGNOSTICS["budget_spent"]
    assert "Requests are still relayed" in http.DIAGNOSTICS["budget_spent"]
    assert "who can reach this port can reach the server" in http.DIAGNOSTICS["not_loopback"]


def test_a_token_for_another_ticket_is_refused_and_used_up():
    with rig() as shop_behind:
        token = shop_behind.hold(call({"ticket_id": 3}))
        for number, cause in ((4, "other_arguments"), (3, "used")):
            sent = call({"ticket_id": number, "confirm_token": token})
            assert text_of(shop_behind.send(sent)) == REFUSALS[cause]
        assert shop_behind.shop.ran == []


def test_a_guarded_tool_that_asks_the_user_itself():
    """What the server asks comes after the confirmation, and its answer in a further call."""
    asks = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"resultType": "input_required", "requestState": "s-1", "inputRequests": {}},
        }
    ).encode()
    answers = {"requestState": "s-1", "inputResponses": {"why": {"action": "accept"}}}
    with rig() as shop_behind:
        shop_behind.shop.answers["tools/call"] = reply("200 OK", JSON_TYPE, body=asks)
        with_a_form = call(_meta=FORMS)
        first = shop_behind.send(with_answer(with_a_form, shop_behind.ask(with_a_form)))
        assert state_of(first) == "s-1"
        again = shop_behind.send(call(_meta=FORMS, **answers))
        assert "vetlayer-confirm" in json.loads(again.body)["result"]["inputRequests"]
        assert "why" in again.body.decode() and len(shop_behind.shop.ran) == 1

        token = shop_behind.hold(call(_meta=NEW))
        confirmed = {"ticket_id": 7, "confirm_token": token}
        assert state_of(shop_behind.send(call(confirmed, _meta=NEW))) == "s-1"
        refused = shop_behind.send(call(confirmed, _meta=NEW, **answers))
        assert text_of(refused) == REFUSALS["used"]
        assert len(shop_behind.shop.ran) == 2


PING = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
LIST = ["Content-Type: application/json", "Accept: application/json, text/event-stream"]


@pytest.mark.parametrize(("allowed", "status"), [(None, 421), ([NAME], 200)])
def test_a_server_of_the_sdk_on_loopback_checks_the_name_too(allowed, status):
    """The setting is the SDK's own default for a server that listens on 127.0.0.1."""
    setting = None if allowed is None else TransportSecuritySettings(allowed_hosts=allowed)
    app = shop([]).streamable_http_app(
        host="127.0.0.1", stateless_http=True, transport_security=setting
    )
    data = request("POST", "/mcp", *LIST, f"Content-Length: {len(PING)}", body=PING, host=NAME)
    with served(app) as port, layer(f"http://127.0.0.1:{port}/mcp", allow_host=[NAME]) as in_front:
        assert ask(in_front, data).status == status


def test_a_server_can_read_another_path_as_its_own_and_the_layer_does_not_relay_it():
    app = shop([]).streamable_http_app(stateless_http=True, transport_security=OPEN)
    with served(app) as port, layer(f"http://127.0.0.1:{port}/mcp") as in_front:
        assert ask(port, post("/%6dcp", *LIST, body=PING)).status == 200
        assert ask(in_front, post("/%6dcp", *LIST, body=PING)).status == 404


def test_a_caller_the_guard_cannot_tell_apart_is_refused_unless_that_is_allowed():
    for allowed in (False, True):
        with rig(allow_anonymous=allowed) as shop_behind:
            told = text_of(send(shop_behind.port, call(), who=None))
            assert ("VetLayer is holding this call" in told) == allowed


def test_a_client_does_not_sign_in_on_a_laptop_when_the_server_names_its_public_address():
    sign_in, calls = SignIn(), []

    async def visit(address: str, ports: dict[str, int]) -> None:
        about = OAuthClientMetadata(client_name="rider", redirect_uris=["http://127.0.0.1:9/back"])
        auth = OAuthClientProvider(address, about, Store(), None, None)
        async with asyncio.timeout(WAIT):
            async with (
                httpx2.AsyncClient(transport=Mapped(ports), auth=auth, timeout=WAIT) as visitor,
                Client(streamable_http_client(address, http_client=visitor)) as client,
            ):
                await client.list_tools()

    with (
        served(sign_in.app()) as pages,
        served(with_its_address(sign_in, calls)) as port,
        layer(f"http://127.0.0.1:{port}/mcp") as in_front,
    ):
        ports = {SHOP: port, SIGN_IN: pages}
        with pytest.raises(Exception) as raised:
            asyncio.run(visit(f"http://127.0.0.1:{in_front}/mcp", ports))
    assert "does not match expected" in messages(raised.value)
    assert not sign_in.tokens and not calls


def messages(error: BaseException) -> str:
    inner = getattr(error, "exceptions", ())
    return " ".join([str(error), *map(messages, inner)])
