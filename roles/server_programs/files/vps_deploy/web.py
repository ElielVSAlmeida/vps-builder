"""Asks web servers. The tests put a fake in its place."""

import socket
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from typing import Protocol
from urllib.parse import urlsplit

from vps_deploy.errors import DeployError

PATIENCE = 10.0  # seconds
LARGEST_ANSWER = 2**20
# Some web servers refuse whoever does not say what it is.
ALWAYS_SENT = {"User-Agent": "vps-builder", "Connection": "close"}


@dataclass(frozen=True)
class Answer:
    """Header names are in small letters."""

    status: int
    headers: dict[str, str]
    body: str


class Web(Protocol):
    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer: ...


class NoAnswer(DeployError):
    """Nothing answered in time, or what came back is not HTTP."""


@contextmanager
def at_most(seconds: float, connected: socket.socket) -> Iterator[None]:
    """Cut the connection off after this time.

    The timeout of a socket starts again with every byte that arrives, so an app that sends
    one now and then could keep its caller waiting forever.
    """
    is_late = threading.Event()

    def cut_off() -> None:
        is_late.set()
        with suppress(OSError):  # it ended by itself in this moment
            connected.shutdown(socket.SHUT_RDWR)

    timer = threading.Timer(seconds, cut_off)
    timer.daemon = True
    timer.start()
    try:
        yield
    except (OSError, HTTPException):
        if not is_late.is_set():
            raise
    finally:
        timer.cancel()
    if is_late.is_set():
        raise TimeoutError(f"it took longer than {seconds} seconds")


class RealWeb:
    """Example: RealWeb().ask("GET", "https://blog.example.com/healthz", {}).status

    Never follows a redirect, which would send the login along to whatever address it names.
    """

    def __init__(self, patience: float = PATIENCE) -> None:
        self._patience = patience

    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer:
        """Every status is an answer, also an error."""
        parts = urlsplit(address)
        path = f"{parts.path or '/'}{'?' if parts.query else ''}{parts.query}"
        try:
            with closing(self._connect(parts.scheme, parts.netloc)) as connection:
                with at_most(self._patience, connection.sock):
                    connection.request(method, path, headers=ALWAYS_SENT | headers)
                    return self._read(connection)
        except (OSError, HTTPException, ValueError) as error:
            raise NoAnswer(f"{address} did not answer: {error}") from error

    def _connect(self, scheme: str, host: str) -> HTTPConnection:
        kind = HTTPSConnection if scheme == "https" else HTTPConnection
        connection = kind(host, timeout=self._patience)
        connection.connect()
        return connection

    @staticmethod
    def _read(connection: HTTPConnection) -> Answer:
        with connection.getresponse() as reply:
            headers = {name.lower(): value for name, value in reply.getheaders()}
            body = reply.read(LARGEST_ANSWER).decode(errors="replace")
            return Answer(reply.status, headers, body)
