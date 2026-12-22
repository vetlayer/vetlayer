"""Fixtures shared by the test modules that read the bike shop over streamable HTTP."""

import pytest
from url_servers import BikeshopServer


@pytest.fixture(scope="module")
def bikeshop():
    """The invented bike shop on a loopback port; `bikeshop.app.requests` logs the headers."""
    server = BikeshopServer().start()
    yield server
    server.stop()
