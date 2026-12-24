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
