import socket

import pytest


def _network_forbidden(*args: object, **kwargs: object) -> None:
    raise AssertionError("network access attempted during tests")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec rule: nothing resolves or contacts an indicator. Any socket use fails the test."""
    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        monkeypatch.setattr(socket, name, _network_forbidden)
