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
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest
from http_guard_support import (
    FORMS,
    NEW,
    OTHER,
    RIDER,
    SESSION,
    call,
    rig,
    rpc,
    send,
    state_of,
    text_of,
    with_token,
)
from http_guard_support import JSON as JSON_TYPE
from http_proxy_support import OK, WAIT, always, ask, command, layer, post, reply, request, server
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientMetadata
from mcp_types import (
    LATEST_PROTOCOL_VERSION,
    ElicitResult,
    InputRequiredResult,
    ListRootsRequest,
    ListRootsResult,
)
from pydantic import BaseModel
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
from test_proxy_http_guard_clients import asking_shop, client_of, guard_of, text
from test_proxy_http_guard_refusals import SENTENCES
from test_readme_install import README, link_targets
from typer.main import get_command

from vetlayer import config
from vetlayer.cli import app
from vetlayer.guard import GUARDED_TOOL_SENTENCE, MAX_EXPIRES_S, MIN_EXPIRES_S, REFUSALS
from vetlayer.proxy import http, http_trail
from vetlayer.proxy.http_guard import GuardLimits
from vetlayer.report import make_report, render_text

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
DECIDED = ("held", "confirmed", "refused")


def says(*sentences: str) -> None:
    """The page has each of these, word for word: a test calls it for what it then tries."""
    for sentence in sentences:
        assert sentence in WORDS, sentence


# --- the page itself ------------------------------------------------------------------------------


def test_the_first_line_says_that_it_is_not_released():
    after_the_title = PAGE.splitlines()[2]
    assert after_the_title == (
        "`vetlayer proxy` in front of an HTTP server is not released yet and may change."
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
    assert len(WORDS.split()) <= 1950  # at 200 words a minute


def test_the_readme_does_not_link_to_it():
    assert [target for target in link_targets(README) if "quickstart" in target.lower()] == []


def test_every_block_is_a_command_or_an_output_and_only_two_ports_are_named():
    assert {kind for kind, _ in BLOCKS} == {"sh", ""}
    assert PAGE.count("```") == 2 * len(BLOCKS)
    named = re.findall(r"(?:127\.0\.0\.1:|--http |on port )(\d+)", PAGE)
    assert set(named) == {SERVER_PORT, LAYER_PORT}


def test_the_block_that_is_not_run_is_the_clone_and_nothing_more():
    assert SETUP == ("git clone https://github.com/vetlayer/vetlayer\ncd vetlayer\nuv sync\n")


def options_of(*path: str) -> set[str]:
    command = get_command(app)
    for name in path:
        command = command.commands[name]
    return {word for parameter in command.params for word in parameter.opts}


def test_every_option_is_one_of_the_command():
    prose = re.sub(r"^```.*?^```$", "", PAGE, flags=re.M | re.S)
    named = set(re.findall(r"(?<![\w-])--[a-z-]+", prose))
    assert named and named <= options_of("proxy")
    for block in SHELL:
        for name, words in re.findall(r"vetlayer (proxy|report) (.*)", block):
            assert set(re.findall(r"(?<!\S)--[a-z-]+", words)) <= options_of(name)


def test_every_config_key_is_one_that_the_config_reader_takes(tmp_path):
    named = re.findall(r"`(\w+)(?: = ([^`]+))?`[^`.]{0,30}under `\[(\w+)\]`", WORDS)
    assert {(table, key) for key, _, table in named} == {
        ("guard", "expires_s"),
        ("guard", "require_recording"),
        ("record", "keep"),
        ("record", "max_total_mb"),
    }
    for key, value, table in named:
        (tmp_path / "config.toml").write_text(f"[{table}]\n{key} = {value or 60}\n")
        assert config.load_config(tmp_path)
    says(f"set `expires_s` under `[guard]`, from {MIN_EXPIRES_S} to {MAX_EXPIRES_S}")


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
        # Without the settings of uv that this machine has: it can warn about one of them on stderr,
        # before the line of the layer.
        ours = {name: value for name, value in os.environ.items() if not name.startswith("UV_")}
        self.env = {
            **ours,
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
        got["server"] = (place.folder / f"terminal-{SERVER_PORT}").read_text()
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
    says("Section 9 of the report is about the guard")
    assert NINE in section
    assert "<unlisted>" not in followed["report"] and "lost" not in section
    lines = [json.loads(line) for line in followed["recorded"].splitlines()]
    decided = [
        (line["tool"], line["guard"]) for line in lines if line.get("tool") and "guard" in line
    ]
    assert decided == [("delete_ticket", "held"), ("delete_ticket", "confirmed")]
    says(
        "Tool and argument names, the client's name and salted hashes of the arguments are always "
        "written, argument values only if you name them in the config."
    )
    asked = [line for line in lines if "args" in line]
    assert {line["args"].get("ticket_id") for line in asked} == {"<redacted:number>"}
    assert all(re.fullmatch("[0-9a-f]{16}", line["args_hash"]) for line in asked)
    assert [line["client"]["name"] for line in lines if "client" in line] == ["mcp"]
    says("A file whose last line is a `session_end` can be removed at any time.")
    assert lines[-1]["kind"] == "session_end"


def test_the_shop_has_nine_tools(followed):
    says("an invented bike shop with nine tools and no sign-in")
    assert "\n  Tools listed: 9\n" in followed["report"]


def test_terminal_1_shows_the_question_and_not_the_held_call(followed):
    says(
        "The server does not get that call. Terminal 1 does show a request: the layer asks the "
        "server whether it accepts this client."
    )
    # The client's own: the two of the start, the list, two reads and the confirmed delete.
    assert followed["server"].count('"POST /mcp ') == 6 + 1


def test_what_is_left_on_the_disk_is_what_the_page_names(followed):
    assert followed["left"] - {"client.py"} == {"config.toml", "salt", "sessions", "index.db"}
    listed = "`config.toml`, `salt` (used to hash arguments), `sessions` with the recordings, and"
    says(f"{listed} `index.db` if you ran a report")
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
    says(
        "on `127.0.0.1` the layer answers 403 to a `Host` that is not local, unless `--allow-host` "
        "names it. If web pages call your server, add `--allow-origin",
        "The layer passes `Host` and `X-Forwarded-*` on as they came.",
    )
    origin = re.search(r"`--allow-origin (\S+)`", PAGE)[1]
    port = place.ports[LAYER_PORT]
    with server(always(OK)) as upstream:
        place.ports[SERVER_PORT] = upstream.port
        with place.running(OWN, LAYER_PORT):
            forwarded = request("GET", "/mcp", "X-Forwarded-Proto: https", host=NAME)
            assert ask(port, forwarded).status == 200
            assert upstream.requests[-1].all("host") == [NAME]
            assert upstream.requests[-1].all("x-forwarded-proto") == ["https"]
            assert ask(port, request("GET", "/mcp", host="other.example.com")).status == 403
            web = request("GET", "/mcp", f"Origin: {origin}", host=NAME)
            assert ask(port, web).status == 403
        with place.running(f"{OWN.strip()} --allow-origin {origin}\n", LAYER_PORT):
            assert ask(port, web).status == 200


# --- what it says ---------------------------------------------------------------------------------


def test_the_numbers_are_those_of_the_code():
    limits = http.Limits()
    says(
        f"lasts {config.DEFAULT_EXPIRES_S} seconds",
        f"get {limits.shutdown} seconds, then they are cut off. The server may still have run a "
        "call that was cut off.",
        f"It takes {limits.posts} POSTs and {limits.others:,} other requests",
        f"{limits.posts} POSTs at once with {limits.body // MIB} MiB each took",
        f"A request body over {limits.body // MIB} MiB gets a 413",
        f"after {limits.first_byte:.0f} seconds is given up with a 504",
        f"`sessions` reaches {config.DEFAULT_MAX_TOTAL_BYTES // MIB // 1024} GiB",
        f"the disk has less than {http_trail.MIN_FREE // MIB} MiB free",
    )


def test_the_sentences_of_the_layer_that_the_page_leans_on():
    assert http._own_headers(503, close=True).count((b"retry-after", b"5")) == 1
    assert "VetLayer deletes no recording" in http.DIAGNOSTICS["budget_spent"]
    assert "Requests are still relayed" in http.DIAGNOSTICS["budget_spent"]
    assert "who can reach this port can reach the server" in http.DIAGNOSTICS["not_loopback"]


def test_a_token_for_another_ticket_is_refused_and_used_up():
    says("It does not work for another ticket number, and trying uses it up.")
    with rig() as shop_behind:
        token = shop_behind.hold(call({"ticket_id": 3}))
        for number, cause in ((4, "other_arguments"), (3, "used")):
            sent = call({"ticket_id": number, "confirm_token": token})
            assert text_of(shop_behind.send(sent)) == REFUSALS[cause]
        assert shop_behind.shop.ran == []


def test_the_token_stays_away_from_the_server():
    says("The server never sees the token.")
    with rig() as shop_behind:
        shop_behind.send(call({"ticket_id": 7, "confirm_token": shop_behind.hold()}))
        assert shop_behind.shop.ran == [call()]


def test_without_a_yes_of_the_server_in_time_a_guarded_call_is_refused():
    assert GuardLimits().ask == 5
    says("Without a yes in 5 seconds, a guarded call is refused.")
    never = threading.Event()
    with rig(limits={"ask": 0.2}) as shop_behind:
        shop_behind.shop.question = lambda seen, connection: never.wait(1)
        assert text_of(shop_behind.send(call())) == SENTENCES["not_accepted"]
        assert shop_behind.shop.ran == []


def test_the_tool_list_has_the_argument_but_for_a_client_with_forms():
    says(
        "In the tool list, each guarded tool gets the argument `confirm_token` and a few words "
        "about it.",
        "A client on the newest version of MCP (2026-07-28) that can show forms gets one for its "
        "user, in place of the token and the added argument.",
    )
    assert LATEST_PROTOCOL_VERSION == "2026-07-28"
    with rig() as shop_behind:
        for meta, added in ((NEW, True), (FORMS, False)):
            answer = shop_behind.send(rpc("tools/list", {"_meta": meta}))
            listed = {tool["name"]: tool for tool in json.loads(answer.body)["result"]["tools"]}
            guarded = listed["delete_ticket"]
            assert ("confirm_token" in guarded["inputSchema"]["properties"]) == added
            assert guarded["description"].endswith(GUARDED_TOOL_SENTENCE) == added
            assert "confirm_token" not in json.dumps(listed["get_ticket"])
        assert state_of(shop_behind.send(call(_meta=FORMS)))


def test_a_call_that_can_be_read_in_two_ways_is_refused():
    says(
        "Calls of other tools are not held. They are refused when a server could read them in two "
        "ways, such as inside a batch, or under a name that differs from a guarded one only in "
        "case, hyphens or underscores."
    )
    with rig() as shop_behind:
        read = call(name="get_ticket")
        assert json.loads(shop_behind.send(read).body)["result"] == {"content": []}
        assert shop_behind.shop.ran == [read]
        assert shop_behind.send([read]).status == 400
        for name in ("Delete_Ticket", "delete-ticket", "deleteticket"):
            assert text_of(shop_behind.send(call(name=name))) == REFUSALS["lookalike"], name
        # The two are examples: this one is refused too.
        assert json.loads(shop_behind.send(call(name="caf\u00e9_menu")).body)["result"]["isError"]
        assert shop_behind.shop.ran == [read]


def test_an_argument_that_the_config_names_is_kept(tmp_path):
    says("under `[record]` in the config, then restart the layer.")  # it is read at the start only
    line = re.search(r"`(keep = [^`]+)` under `\[record\]`", WORDS)[1]
    (tmp_path / "config.toml").write_text(f"[record]\n{line}\n")
    kept = config.load_config(tmp_path).allowlist
    with rig(tmp_path, trail={"allowlist": kept}) as shop_behind:
        shop_behind.send(rpc("tools/list"))
        shop_behind.hold(call({"ticket_id": 3}))
    lines = [json.loads(line) for line in recorded(tmp_path).splitlines()]
    assert [line["args"] for line in lines if "args" in line] == [{"ticket_id": 3}]


def test_without_the_option_and_a_config_there_is_no_guard(tmp_path):
    says("Without it and without a config, the layer starts with no guard.")
    data = post("/mcp", JSON_TYPE, body=json.dumps(call()).encode())
    with server(always(OK)) as upstream, command(upstream.url, tmp_path) as running:
        assert ask(running.port, data).body == b'{"ok":true}'
        assert [json.loads(seen.body) for seen in upstream.requests] == [call()]


def test_the_layer_relays_one_path_to_the_letter_and_the_well_known_ones():
    says(
        "The path stays the same, to the letter: `/mcp/` is not `/mcp`. The layer relays that path "
        "and `/.well-known/`, and answers 404 to the rest.",
        "The layer has no page for health checks.",
        "A server with the older SSE transport, which has two paths, does not work behind it.",
    )
    with server(always(OK)) as upstream, layer(upstream.url) as port:
        for target, status in (
            ("/mcp", 200),
            ("/.well-known/oauth-protected-resource/mcp", 200),
            ("/mcp/", 404),
            ("/health", 404),
            ("/", 404),
            ("/sse", 404),
            ("/messages", 404),
        ):
            assert ask(port, request("GET", target)).status == status, target


def test_on_another_address_neither_name_is_checked():
    says("and leave out `--allow-host`. The layer then checks neither `Host` nor `Origin`")
    data = request("GET", "/mcp", "Origin: https://other.example.com", host="other.example.com")
    with server(always(OK)) as upstream, layer(upstream.url, listen="0.0.0.0:0") as port:
        assert ask(port, data).status == 200


def test_the_server_gets_its_own_name_with_the_option():
    says("add `--rewrite-host`, which sends the server its own name as `Host`")
    with server(always(OK)) as upstream, layer(upstream.url, rewrite_host=True) as port:
        assert ask(port, request("GET", "/mcp")).status == 200
        assert upstream.requests[-1].all("host") == [f"127.0.0.1:{upstream.port}"]


def test_who_counts_as_one_caller():
    says(
        "It goes by the `Authorization` header, or else by the session id.",
        "Clients that share one `Authorization` value are one caller: each can confirm what "
        "another was asked.",
        "A client whose access token was refreshed is a new caller, and has to ask again for a "
        "held call.",
    )
    with rig() as shop_behind:
        first, second = SESSION, "Mcp-Session-Id: bikeshop-session-2"
        for headers, who, runs in (
            ((first, second), (RIDER, RIDER), True),
            ((first, first), (RIDER, OTHER), False),
            ((first, first), (None, None), True),
            ((first, second), (None, None), False),
        ):
            before = len(shop_behind.shop.ran)
            token = shop_behind.hold(call(), headers[0], who=who[0])
            shop_behind.send(with_token(call(), token), headers[1], who=who[1])
            assert len(shop_behind.shop.ran) - before == runs, (headers, who)


def test_a_client_without_a_place_for_its_recording(tmp_path, capfd):
    limits = http_trail.TrailLimits()
    files = http.files_needed(http.Limits()) - http.FEW_RECORDINGS + limits.recordings
    room = 8 * MIB
    assert http.recordings_at_once(http.Limits(), None, room) == limits.recordings
    assert http.recordings_at_once(http.Limits(), None, room - MIB) < limits.recordings
    says(
        f"More than {limits.recordings:,} recordings at once.",
        f"(Under {files:,} open files or `max_total_mb = {room // MIB}`: fewer, at least "
        f"{http.FEW_RECORDINGS}.)",
        f"When all are open and none idle for {limits.spare:.0f} seconds, a new client goes "
        "unrecorded, and the layer says so. The guard goes on. A later recording counts only that "
        "client's held, confirmed and refused calls, as `<lost>` without the tool.",
    )
    with rig(tmp_path, trail={"recordings": 1}) as shop_behind:
        shop_behind.send(rpc("tools/list"))
        read = call(name="get_ticket")
        shop_behind.send(read, who=OTHER)
        token = shop_behind.hold(who=OTHER)
        for _ in range(2):  # the second time it is used up
            shop_behind.send(with_token(call(), token), who=OTHER)
        assert shop_behind.shop.ran == [read, call()]
    assert http.DIAGNOSTICS["recordings_full"] in capfd.readouterr().err
    found = make_report(tmp_path).data["guard"]
    assert [found["lost"][word] for word in DECIDED] == [1, 1, 1], found
    lines = [json.loads(line) for line in recorded(tmp_path).splitlines()]
    assert not [line for line in lines if line.get("method") == "tools/call"]
    assert "<lost>" in render_text(make_report(tmp_path).data)


def test_the_limits_of_requests_and_bodies():
    says(
        "One more gets a 503 with `Retry-After`, and the server does not see it.",
        "MiB gets a 413; `--max-body-mb` changes that.",
        "is given up with a 504",
    )
    large = post("/mcp", body=b" " * (MIB + 1))
    never = threading.Event()
    with server(always(OK)) as upstream:
        with layer(upstream.url, posts=0) as port:
            assert ask(port, post("/mcp")).status == 503
        with layer(upstream.url, max_body_mb="1") as port:
            assert ask(port, large).status == 413
        assert upstream.requests == []
        with layer(upstream.url, max_body_mb="2") as port:
            assert ask(port, large).status == 200
    with server(lambda seen, connection: never.wait(1)) as upstream:
        with layer(upstream.url, first_byte=0.2) as port:
            assert ask(port, post("/mcp")).status == 504


def test_a_restart_forgets_the_token_and_recording_that_stopped_holds_up_nothing(tmp_path):
    says(
        "After a restart, an old token is refused and the client has to ask again.",
        "so another one refuses them.",
        "Requests go on, guarded calls too.",
    )
    with rig() as shop_behind:
        old = shop_behind.hold()
    full = {"max_total_bytes": 1}
    with rig(tmp_path, trail=full) as shop_behind:
        assert text_of(shop_behind.send(with_token(call(), old))) == REFUSALS["unknown_token"]
        shop_behind.send(with_token(call(), shop_behind.hold()))
        assert shop_behind.shop.ran == [call()]
    assert '"confirmed"' not in recorded(tmp_path)


def test_with_require_recording_a_guarded_call_that_cannot_be_recorded_is_refused(tmp_path):
    says(
        "With `require_recording = true` under `[guard]`, guarded calls that cannot be recorded "
        "are refused."
    )
    with rig(tmp_path, trail={"max_total_bytes": 1}, require_recording=True) as shop_behind:
        assert text_of(shop_behind.send(call())) == SENTENCES["not_recorded"]
        read = call(name="get_ticket")
        shop_behind.send(read)
        assert shop_behind.shop.ran == [read]


def test_a_refusal_with_a_200_causes_a_recording_and_a_401_does_not(tmp_path):
    says(
        "A server that refuses callers with a 200 and an error inside looks as if it accepted "
        "them, so they can cause recordings."
    )
    inside = b'{"jsonrpc":"2.0","id":1,"error":{"code":-32001,"message":"no"}}'
    for status, files in (("401 Unauthorized", 0), ("200 OK", 1)):
        with rig(tmp_path) as shop_behind:
            shop_behind.shop.answers["tools/list"] = reply(status, JSON_TYPE, body=inside)
            shop_behind.send(rpc("tools/list"))
        assert len(list(tmp_path.glob("sessions/*"))) == files


def test_a_guarded_name_that_the_server_does_not_list_is_told():
    says(
        "If a name in your config is not in the server's tool list, the layer prints a line once a "
        "client has listed the tools."
    )
    with rig(tools=("delete_ticket", "no_such_tool")) as shop_behind:
        assert shop_behind.said == []
        shop_behind.send(rpc("tools/list"))
        wait_until(lambda: shop_behind.said)  # the client has its list before the line is printed
        assert shop_behind.said == ["guarded_not_listed"]


# --- a guarded tool that asks for something while it runs ---

ASKS = (
    "With a session id this works as before.",
    "In the newest version of MCP, a client with forms has its user confirm twice, the second time "
    "with the answers shown. One without forms cannot finish: its answers come with the token that "
    "is used up.",
)


class Why(BaseModel):
    why: str


async def person(context, params) -> ElicitResult:
    """Says yes to the layer, and answers the server."""
    mine = params.message.startswith("VetLayer")
    return ElicitResult(action="accept", content={"confirm": True} if mine else {"why": "old"})


def test_with_a_session_id_a_tool_that_asks_is_confirmed_once_with_the_token():
    says(*ASKS)
    ran, made = [], MCPServer("bikeshop")

    @made.tool()
    async def delete_ticket(ticket_id: int, context: Context) -> str:
        """Delete one repair ticket, after asking why."""
        given = await context.elicit("Why?", Why)
        ran.append((ticket_id, given.data.why))
        return "deleted"

    async def run(port: int) -> None:
        async with client_of(port, "legacy", person, who=None) as client:
            held = text(await client.call_tool("delete_ticket", {"ticket_id": 1}))
            token = re.search(r"token: (\S+)", held)[1]
            confirmed = {"ticket_id": 1, "confirm_token": token}
            assert text(await client.call_tool("delete_ticket", confirmed)) == "deleted"

    with (
        served(made.streamable_http_app(transport_security=OPEN)) as port,
        layer(f"http://127.0.0.1:{port}/mcp", guard=guard_of()) as in_front,
    ):
        asyncio.run(run(in_front))
    assert ran == [(1, "old")]


def test_in_the_newest_version_a_client_with_forms_confirms_a_tool_that_asks_twice():
    says(*ASKS)
    ran, asked = [], []

    async def noted(context, params) -> ElicitResult:
        asked.append(params.message)
        return await person(context, params)

    async def run(port: int) -> None:
        async with client_of(port, "auto", noted) as client:
            assert text(await client.call_tool("delete_ticket", {"ticket_id": 1})) == "deleted"

    with (
        served(asking_shop(ran)) as port,
        layer(f"http://127.0.0.1:{port}/mcp", guard=guard_of()) as in_front,
    ):
        asyncio.run(run(in_front))
    first, question, second = asked
    assert question == "Why?" and '"why":"old"' in second and "why" not in first
    assert len(ran) == 1


def test_in_the_newest_version_a_client_without_forms_cannot_finish_a_tool_that_asks():
    says(*ASKS)
    ran, asked, made = [], [], MCPServer("bikeshop")

    @made.tool()
    def delete_ticket(ticket_id: int, context: Context) -> str | InputRequiredResult:
        """Delete one repair ticket, after asking for the client's folders."""
        if not context.input_responses:
            return InputRequiredResult(input_requests={"where": ListRootsRequest()})
        ran.append(ticket_id)
        return "deleted"

    async def folders(context) -> ListRootsResult:
        asked.append(1)
        return ListRootsResult(roots=[])

    async def visit(port: int, guarded: bool) -> str:
        headers = {"Authorization": "Bearer rider-1"}
        url = f"http://127.0.0.1:{port}/mcp"
        async with asyncio.timeout(WAIT):
            async with (
                httpx2.AsyncClient(timeout=WAIT, headers=headers) as visitor,
                Client(
                    streamable_http_client(url, http_client=visitor), list_roots_callback=folders
                ) as client,
            ):
                arguments = {"ticket_id": 1}
                if guarded:
                    held = text(await client.call_tool("delete_ticket", arguments))
                    arguments["confirm_token"] = re.search(r"token: (\S+)", held)[1]
                return text(await client.call_tool("delete_ticket", arguments))

    with (
        served(made.streamable_http_app(transport_security=OPEN)) as port,
        layer(f"http://127.0.0.1:{port}/mcp", guard=guard_of()) as in_front,
    ):
        assert asyncio.run(visit(port, False)) == "deleted" and ran == [1]
        assert asyncio.run(visit(in_front, True)) == REFUSALS["used"]
    assert ran == [1] and len(asked) == 2


PING = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
LIST = ["Content-Type: application/json", "Accept: application/json, text/event-stream"]


WEB = "https://app.example.com"


@pytest.mark.parametrize(
    ("hosts", "origins", "status"),
    [(None, None, 421), ([NAME], [], 403), ([NAME], [WEB], 200)],
)
def test_a_server_of_the_sdk_on_loopback_checks_the_names_too(hosts, origins, status):
    """The setting is the SDK's own default for a server that listens on 127.0.0.1."""
    says(
        "One made with the MCP Python SDK that listens on `127.0.0.1` answers 421 to another "
        "`Host` and 403 to another `Origin`. List yours in `allowed_hosts` and `allowed_origins` "
        "of its `transport_security` setting."
    )
    setting = None
    if hosts is not None:
        setting = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)
    app = shop([]).streamable_http_app(
        host="127.0.0.1", stateless_http=True, transport_security=setting
    )
    headers = [*LIST, f"Origin: {WEB}", f"Content-Length: {len(PING)}"]
    data = request("POST", "/mcp", *headers, body=PING, host=NAME)
    allowed = {"allow_host": [NAME], "allow_origin": [WEB]}
    with served(app) as port, layer(f"http://127.0.0.1:{port}/mcp", **allowed) as in_front:
        assert ask(in_front, data).status == status


def test_a_server_can_read_another_path_as_its_own_and_the_layer_does_not_relay_it():
    says(
        "Never send only `/mcp` to the layer and the rest to the server: one made with the MCP "
        "Python SDK reads `/%6dcp` as `/mcp`"
    )
    app = shop([]).streamable_http_app(stateless_http=True, transport_security=OPEN)
    with served(app) as port, layer(f"http://127.0.0.1:{port}/mcp") as in_front:
        assert ask(port, post("/%6dcp", *LIST, body=PING)).status == 200
        assert ask(in_front, post("/%6dcp", *LIST, body=PING)).status == 404


def test_a_caller_the_guard_cannot_tell_apart_is_refused_unless_that_is_allowed():
    says(
        "Without either, guarded calls are refused.",
        "`--allow-anonymous` counts all callers without either as one.",
    )
    for allowed in (False, True):
        with rig(allow_anonymous=allowed) as shop_behind:
            told = text_of(send(shop_behind.port, call(), who=None))
            assert ("VetLayer is holding this call" in told) == allowed


def test_a_client_does_not_sign_in_on_a_laptop_when_the_server_names_its_public_address():
    says(
        "Sign-in does not work there if the server has its public address in its config: the "
        "client sees another address and refuses."
    )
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
