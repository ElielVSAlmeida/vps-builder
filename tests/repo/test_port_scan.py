"""N1: the scanner tells open, refused and silent ports apart."""

import asyncio
import socket
import sys
from collections.abc import Iterator

import pytest
from conftest import PROJECT

sys.path.append(str(PROJECT / "verify"))

import port_scan

SILENT = "192.0.2.1"  # reserved for documentation, so nothing answers


@pytest.fixture
def listening_port() -> Iterator[int]:
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()[1]


@pytest.fixture
def unused_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return server.getsockname()[1]


def test_N1_open_and_refused_ports_are_told_apart(
    listening_port: int, unused_port: int
) -> None:
    result = asyncio.run(port_scan.scan("127.0.0.1", [listening_port, unused_port]))
    assert result == port_scan.ScanResult([listening_port], [unused_port])


def test_N1_unreachable_network_is_an_error_and_not_a_closed_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_route(address: str, port: int) -> None:
        raise OSError(101, "Network is unreachable")

    monkeypatch.setattr(asyncio, "open_connection", no_route)
    with pytest.raises(ExceptionGroup):
        asyncio.run(port_scan.scan(SILENT, [80]))


def test_N1_silent_port_is_neither_open_nor_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def never_answers(address: str, port: int) -> None:
        await asyncio.sleep(60)

    monkeypatch.setattr(asyncio, "open_connection", never_answers)
    monkeypatch.setattr(port_scan, "PATIENCE", 0.01)
    assert asyncio.run(port_scan.scan(SILENT, [80])) == port_scan.ScanResult()
