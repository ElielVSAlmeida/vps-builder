"""The only way to the network. The tests put a fake in its place."""

import http.client
import json
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

type Json = Any

PATIENCE = 30  # seconds


class GrafanaError(Exception):
    """Grafana cannot be reached, or refused something. Never has a token in it."""


@dataclass(frozen=True)
class Answer:
    status: int
    content: Json

    def expect(self, *statuses: int) -> Json:
        """The content, if the status is one of these."""
        if self.status not in statuses:
            raise GrafanaError(
                f"answered {self.status}, expected {statuses}: {str(self.content)[:300]}"
            )
        return self.content


class Web(Protocol):
    def ask(self, method: str, path: str, content: Json = None) -> Answer: ...


class RealWeb:
    """Example: RealWeb("https://example.grafana.net", token).ask("GET", "/api/health")"""

    def __init__(self, address: str, token: str, authority: str = "") -> None:
        self._address = address
        self._token = token
        self._trust = ssl.create_default_context(cadata=authority or None)
        if authority:
            self._trust.load_default_certs()

    def ask(self, method: str, path: str, content: Json = None) -> Answer:
        """Every status is an answer, also an error."""
        sent = None if content is None else json.dumps(content).encode()
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        address = self._address + path
        question = urllib.request.Request(address, sent, headers, method=method)
        try:
            return self._answer(question)
        except (OSError, http.client.HTTPException) as error:
            raise GrafanaError(f"{address} did not answer: {error}") from error

    def _answer(self, question: urllib.request.Request) -> Answer:
        try:
            with urllib.request.urlopen(
                question, timeout=PATIENCE, context=self._trust
            ) as reply:
                return Answer(reply.status, as_json(reply.read()))
        except urllib.error.HTTPError as reply:
            with reply:
                return Answer(reply.code, as_json(reply.read()))


def as_json(said: bytes) -> Json:
    """The text itself when it is no JSON, such as the page of a proxy."""
    try:
        return json.loads(said)
    except ValueError:
        return said.decode(errors="replace")
