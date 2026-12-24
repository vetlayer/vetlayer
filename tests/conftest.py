"""Fixtures shared by the test modules that read the bike shop over streamable HTTP."""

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
    """Names looked up that are not loopback; a scan test must never ask a resolver for one."""

    def __init__(self) -> None:
        self.offenders: list[str] = []


@pytest.fixture
def no_outside_lookup(monkeypatch):
    """Fail the test if a name other than loopback is looked up through `socket.getaddrinfo`.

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

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    yield guard
    assert guard.offenders == [], "a test looked up a name outside this machine"
