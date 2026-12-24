"""Fixtures shared by the test modules that read the bike shop over streamable HTTP."""

import errno
import ipaddress

import pytest
from url_servers import BikeshopServer


@pytest.fixture(scope="module")
def bikeshop():
    """The invented bike shop on a loopback port; `bikeshop.app.requests` logs the headers."""
    server = BikeshopServer().start()
    yield server
    server.stop()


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
