"""M1, M4: every visit leaves one line that can be followed, without anything secret in it.

Needs the test machines: tests/vm/start
"""

import json
from typing import Any

import bench
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")

BLOG = "https://blog.example.com"
SECRET = "do-not-keep-this"
# Links to change a password, sessions and logins, as every website has them.
SECRETIVE = ("-H", f"Cookie: session={SECRET}", "-H", f"Authorization: Bearer {SECRET}")


def web_server_log() -> str:
    return bench.as_root("docker logs --since 5m web-caddy-1 2>&1")


def line_of(request_id: str) -> dict[str, Any]:
    lines = [json.loads(line) for line in web_server_log().splitlines()]
    found = [line for line in lines if line.get("uuid") == request_id]
    assert len(found) == 1, f"{len(found)} lines about one visit"
    return found[0]


def test_M4_a_visit_has_one_id_for_the_server_and_the_app() -> None:
    chosen = ("-H", "X-Request-ID: chosen-by-the-visitor", *bench.AS_VISITOR)
    answer = bench.fetch(f"{BLOG}/report?token={SECRET}", *chosen, *SECRETIVE)
    request_id = json.loads(answer.stdout)["request_id"]
    assert request_id and request_id != "chosen-by-the-visitor"

    line = line_of(request_id)
    assert line["app"] == "blog"
    assert line["container"] == "app-blog-web-1"
    assert line["status"] == 200
    assert 0 < line["duration"] < 40
    assert line["request"]["uri"] == "/report"
    assert line["request"]["client_ip"] == bench.VISITOR, "not Cloudflare's address"


@pytest.mark.parametrize("page", ["healthz", "crash", "missing/../healthz"])
def test_M4_nothing_secret_is_in_the_log_of_the_web_server(page: str) -> None:
    """The second one also makes it write down an error, in a line of another kind."""
    bench.fetch(f"{BLOG}/{page}?token={SECRET}", *SECRETIVE)
    log = web_server_log()
    assert '"handled request"' in log, "NOT TESTED: no visit is in the log"
    assert SECRET not in log
