import socket

import pytest

_REAL_SOCKET = socket.socket  # kept before any test replaces it
_LOOPBACK = frozenset({"127.0.0.1", "::1"})


def _network_forbidden(*args: object, **kwargs: object) -> None:
    raise AssertionError("network access attempted during tests")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec rule: nothing resolves or contacts an indicator. Any socket use fails the test."""
    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        monkeypatch.setattr(socket, name, _network_forbidden)


class _LoopbackOnlySocket(_REAL_SOCKET):
    """A socket that can only connect within this machine and cannot send datagrams."""

    def connect(self, address: tuple[object, ...]) -> None:  # type: ignore[override]
        if address[0] not in _LOOPBACK:
            _network_forbidden()
        super().connect(address)

    def connect_ex(self, address: tuple[object, ...]) -> int:  # type: ignore[override]
        if address[0] not in _LOOPBACK:
            _network_forbidden()
        return super().connect_ex(address)

    def sendto(self, *args: object) -> int:  # type: ignore[override]
        _network_forbidden()
        return 0


@pytest.fixture
def event_loop_sockets(no_network: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """For tests that run an asyncio event loop, such as the API test client: the loop wakes itself
    through a loopback socket pair. Name lookups, create_connection and connections to any other
    address still fail."""
    monkeypatch.setattr(socket, "socket", _LoopbackOnlySocket)
