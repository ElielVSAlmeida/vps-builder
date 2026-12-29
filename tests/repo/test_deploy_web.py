"""The programs' only way to other web servers, tried with a real one on this computer."""

import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from vps_deploy.web import NoAnswer, RealWeb


class Page(BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None]] = []

    def do_GET(self) -> None:
        self.seen.append((self.path, self.headers.get("Authorization")))
        kind = self.path.rpartition("/")[0].strip("/")
        with suppress(OSError):  # whoever asked did not wait for the rest
            {"slow-start": self.start_slowly}.get(kind, self.start)()
            {"slow": self.trickle, "cut-off": self.cut_off}.get(kind, self.hello)()

    def start(self) -> None:
        self.send_response(int(self.path.rpartition("/")[2]))
        self.send_header("Docker-Content-Digest", "sha256:1")
        self.send_header("Location", "/200")
        if "cut-off" in self.path:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def start_slowly(self) -> None:
        self.wfile.write(b"HTTP/1.0 200 OK\r\n")
        self.trickle()

    def hello(self) -> None:
        self.wfile.write(b"hello")

    def cut_off(self) -> None:
        self.wfile.write(b"ff\r\nhello")

    def trickle(self) -> None:
        """Each byte in time, but never all of them."""
        for _ in range(100):
            self.wfile.write(b"x")
            time.sleep(0.05)

    def log_message(self, *_: object) -> None:
        return None


@pytest.fixture
def address() -> Iterator[str]:
    Page.seen.clear()
    with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        server.block_on_close = False
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


@pytest.mark.parametrize("status", [200, 404, 429, 500])
def test_every_status_is_an_answer(address: str, status: int) -> None:
    answer = RealWeb().ask("GET", f"{address}/{status}", {})
    assert (answer.status, answer.body) == (status, "hello")
    assert answer.headers["docker-content-digest"] == "sha256:1"


@pytest.mark.parametrize("path", ["slow/200", "slow/500", "slow-start/200"])
def test_an_answer_that_never_ends_is_none(address: str, path: str) -> None:
    """Found on 2026-12-29: one app that did this hid the numbers of all apps."""
    started = time.monotonic()
    with pytest.raises(NoAnswer, match="longer than 0.3 seconds"):
        RealWeb(patience=0.3).ask("GET", f"{address}/{path}", {})
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("status", [200, 500])
def test_an_answer_that_is_cut_off_is_none(address: str, status: int) -> None:
    with pytest.raises(NoAnswer, match="did not answer"):
        RealWeb().ask("GET", f"{address}/cut-off/{status}", {})


def test_a_login_is_not_sent_on_to_where_a_redirect_leads(address: str) -> None:
    answer = RealWeb().ask("GET", f"{address}/302", {"Authorization": "Basic x"})
    assert answer.status == 302
    assert Page.seen == [("/302", "Basic x")]


def test_nobody_there_is_an_error_that_names_the_address() -> None:
    with pytest.raises(NoAnswer, match="http://127.0.0.1:1/ did not answer"):
        RealWeb().ask("GET", "http://127.0.0.1:1/", {})
