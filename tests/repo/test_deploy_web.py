"""The deploy program's only way to the network, tried with a real server on this computer."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from vps_deploy.web import NoAnswer, RealWeb


class Page(BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None]] = []

    def do_GET(self) -> None:
        self.seen.append((self.path, self.headers.get("Authorization")))
        self.send_response(int(self.path.strip("/")))
        self.send_header("Docker-Content-Digest", "sha256:1")
        self.send_header("Location", "/200")
        self.end_headers()
        self.wfile.write(b"hello")

    def log_message(self, *_: object) -> None:
        return None


@pytest.fixture
def address() -> Iterator[str]:
    Page.seen.clear()
    with HTTPServer(("127.0.0.1", 0), Page) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


@pytest.mark.parametrize("status", [200, 404, 429, 500])
def test_every_status_is_an_answer(address: str, status: int) -> None:
    answer = RealWeb().ask("GET", f"{address}/{status}", {})
    assert (answer.status, answer.body) == (status, "hello")
    assert answer.headers["docker-content-digest"] == "sha256:1"


def test_a_login_is_not_sent_on_to_where_a_redirect_leads(address: str) -> None:
    answer = RealWeb().ask("GET", f"{address}/302", {"Authorization": "Basic x"})
    assert answer.status == 302
    assert Page.seen == [("/302", "Basic x")]


def test_nobody_there_is_an_error_that_names_the_address() -> None:
    with pytest.raises(NoAnswer, match="http://127.0.0.1:1/ did not answer"):
        RealWeb().ask("GET", "http://127.0.0.1:1/", {})
