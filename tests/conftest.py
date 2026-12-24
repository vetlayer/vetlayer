"""Fixtures shared by the test modules that read the bike shop over streamable HTTP."""

import pytest
from url_servers import BikeshopServer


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
