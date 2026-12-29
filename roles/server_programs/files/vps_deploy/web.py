"""Asks web servers. The tests put a fake in its place."""

import http.client
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from vps_deploy.errors import DeployError

PATIENCE = 10  # seconds
LARGEST_ANSWER = 2**20


@dataclass(frozen=True)
class Answer:
    """Header names are in small letters."""

    status: int
    headers: dict[str, str]
    body: str


class Web(Protocol):
    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer: ...


class NoAnswer(DeployError):
    """Nothing answered, or what came back is not HTTP."""


class StayHere(urllib.request.HTTPRedirectHandler):
    """Following a redirect would send the login along, to whatever address it names."""

    def redirect_request(self, *_: object) -> None:
        return None


class RealWeb:
    """Example: RealWeb().ask("GET", "https://blog.example.com/healthz", {}).status"""

    def __init__(self, patience: float = PATIENCE) -> None:
        self._patience = patience
        # No proxy either: the answers are for this server alone.
        no_proxy = urllib.request.ProxyHandler({})
        self._opener = urllib.request.build_opener(StayHere, no_proxy)

    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer:
        """Every status is an answer, also an error."""
        question = urllib.request.Request(address, method=method, headers=headers)
        try:
            with self._opener.open(question, timeout=self._patience) as reply:
                return self._read(reply)
        except urllib.error.HTTPError as reply:
            with reply:
                return self._read(reply)
        except (OSError, http.client.HTTPException) as error:
            raise NoAnswer(f"{address} did not answer: {error}") from error

    @staticmethod
    def _read(reply: http.client.HTTPResponse | urllib.error.HTTPError) -> Answer:
        headers = {name.lower(): value for name, value in reply.headers.items()}
        body = reply.read(LARGEST_ANSWER).decode(errors="replace")
        return Answer(reply.status or 0, headers, body)
