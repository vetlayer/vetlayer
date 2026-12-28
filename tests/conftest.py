"""Fixtures shared by several test modules: the bike shop over streamable HTTP, the wheel and
sdist that `uv build` makes from this repository, and the guards the scan tests run under (no
pause between domains, no lookup or connection outside this machine)."""

import errno
import ipaddress
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest
from url_servers import BikeshopServer

ROOT = Path(__file__).resolve().parent.parent


class BuiltDist(NamedTuple):
    wheel: Path
    sdist: Path


def build_into(source: Path, out: Path) -> None:
    """Run `uv build` on the tree at `source`, writing both files to `out`."""
    result = subprocess.run(
        ["uv", "build", "--out-dir", str(out), str(source)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="module")
def bikeshop():
    """The invented bike shop on a loopback port; `bikeshop.app.requests` logs the headers."""
    server = BikeshopServer().start()
    yield server
    server.stop()


@pytest.fixture(scope="session", autouse=True)
def no_upstream_outlives_the_proxy_tests():
    """Every upstream process the proxy tests saw must be gone when the session ends."""
    yield
    from proxy_support import STARTED, is_ours, kill_group

    stray = []
    for pid, needle in STARTED.items():
        if is_ours(pid, needle):
            stray.append(pid)
            kill_group(pid)
    assert not stray, f"upstream processes left running: {stray}"


@pytest.fixture(autouse=True)
def no_thread_reaches_the_excepthook(request):
    """A proxy thread that dies of an exception would print a traceback; none may."""
    if not request.node.path.name.startswith("test_proxy"):
        yield
        return
    import threading

    seen = []
    previous = threading.excepthook
    threading.excepthook = lambda args: seen.append(args)
    try:
        yield
    finally:
        threading.excepthook = previous
    assert not seen, f"a thread raised: {[a.exc_value for a in seen]}"


@pytest.fixture(autouse=True)
def proxy_tests_run_in_an_empty_directory(request, tmp_path, monkeypatch):
    """The proxy reads `./.vetlayer/config.toml` without `--dir`; its tests never see a real one."""
    if request.node.path.name.startswith("test_proxy"):
        monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def proxy_tests_see_the_streams_open_at_start(request, monkeypatch):
    """The proxy refuses to start when `sys.__stdin__` or `sys.__stdout__` is None, as the
    interpreter leaves them when the descriptor was closed at its start. A test runner started
    with stdin closed has None there while pytest's capture holds `/dev/null` on 0, so the proxy
    tests that run the command in this process get an open file in its place. The tests of the
    refusal itself run the proxy in a process of its own or make the descriptor fail."""
    if not request.node.path.name.startswith("test_proxy"):
        yield
        return
    missing = [name for name in ("__stdin__", "__stdout__") if getattr(sys, name) is None]
    with open(os.devnull, "r+") as stand_in, monkeypatch.context() as patch:
        for name in missing:
            patch.setattr(sys, name, stand_in)
        yield


@pytest.fixture
def proxy_here(monkeypatch, capfdbinary):
    """`vetlayer proxy` run by the test's own process, for command lines that start nothing."""
    from proxy_support import ProxyHere

    return ProxyHere(monkeypatch, capfdbinary)


@pytest.fixture(scope="session")
def built_dist(tmp_path_factory):
    """The wheel and sdist that `uv build` makes from this repository, in a temp directory."""
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH, so the distribution files cannot be built")
    out = tmp_path_factory.mktemp("dist")
    build_into(ROOT, out)
    (wheel,) = out.glob("*.whl")
    (sdist,) = out.glob("*.tar.gz")
    return BuiltDist(wheel=wheel, sdist=sdist)


PROXY_VARIABLES = {"HTTPS_PROXY", "ALL_PROXY", "HTTP_PROXY", "NO_PROXY"}


@pytest.fixture(autouse=True)
def no_proxy_from_the_shell(monkeypatch):
    """No test depends on the proxy variables of the shell that runs the suite, in any letter
    case; a test that wants one sets it itself. A module that runs the package tools (`uv`,
    `pip`) overrides this fixture with one that does nothing."""
    for name in [name for name in os.environ if name.upper() in PROXY_VARIABLES]:
        monkeypatch.delenv(name)


@pytest.fixture
def no_domain_pause(monkeypatch):
    """Scan tests that run many entries on 127.0.0.1 do not wait between them."""
    from vetlayer import scan

    monkeypatch.setattr(scan, "DOMAIN_PAUSE_S", 0, raising=False)


LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}


class LookupGuard:
    """Names looked up and addresses connected to outside this machine, in a scan test."""

    def __init__(self) -> None:
        self.offenders: list[str] = []
        self.connections: list[str] = []


@pytest.fixture
def no_outside_lookup(monkeypatch):
    """Fail the test if a name other than loopback is looked up through `socket.getaddrinfo`,
    or a socket connects to an IP address that is not loopback.

    A name under `.invalid` is answered at once with a failed lookup, as a resolver would, and
    is not counted; no query leaves the machine.
    """
    import socket

    real = socket.getaddrinfo
    guard = LookupGuard()

    def lookup(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name in LOOPBACK_NAMES or name is None:
            return real(host, *args, **kwargs)
        if name.endswith(".invalid"):
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        guard.offenders.append(str(name))
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    def outside(self, address) -> bool:
        if self.family not in (socket.AF_INET, socket.AF_INET6):
            return False
        host = address[0] if isinstance(address, tuple) else address
        if host in LOOPBACK_NAMES:
            return False
        try:
            return not ipaddress.ip_address(host).is_loopback
        except ValueError:
            return True

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def connect(self, address):
        if outside(self, address):
            guard.connections.append(str(address[0]))
            raise ConnectionRefusedError(errno.ECONNREFUSED, "refused by the test guard")
        return real_connect(self, address)

    def connect_ex(self, address):
        if outside(self, address):
            guard.connections.append(str(address[0]))
            return errno.ECONNREFUSED
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    yield guard
    assert guard.offenders == [], "a test looked up a name outside this machine"
    assert guard.connections == [], "a test connected a socket outside this machine"
