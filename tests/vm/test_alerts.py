"""M1, M3, M6, M8: real trouble on the server ends up as an email of the owner.

Needs the test machines: tests/vm/start
"""

import json
from collections.abc import Iterator
from typing import Any

import bench
import pytest
import watched
from test_collector import say
from watched import wait_for

pytestmark = pytest.mark.usefixtures("installed_server")

MAILBOX = "http://127.0.0.1:8025/api/v1"
CHECKS = "https://localhost:2300/checks/api/v1/check/list"
# A minute until the number arrives, 2 or 5 until the alert starts, a minute until Grafana
# looks again, 30 seconds in which others can join, and a minute for new settings.
PATIENCE = 660


def from_outside(address: str) -> Any:
    answer = bench.outside(f"curl -sS --fail-with-body {address}")
    assert answer.returncode == 0, answer.stdout + answer.stderr
    return json.loads(answer.stdout)


def emails() -> dict[str, str]:
    """What the owner got, by subject. Of the same subject, the newest."""
    found = from_outside(f"'{MAILBOX}/messages?limit=200'")["messages"]
    return {mail["Subject"]: mail["ID"] for mail in reversed(found)}


def text_of(subject: str) -> str:
    identity = wait_for(lambda: emails().get(subject), f"email {subject!r}", PATIENCE)
    mail = from_outside(f"{MAILBOX}/message/{identity}")
    assert [to["Address"] for to in mail["To"]] == ["owner@example.com"]
    return " ".join((mail["Text"] or mail["HTML"]).split())


@pytest.fixture(scope="module")
def trouble(installed_server: None) -> Iterator[None]:
    """Everything at once, because each email takes minutes. The app shop hangs, one of the
    others writes too much, someone logs in from elsewhere, and the disk fills up."""
    bench.outside(f"curl -sS -X DELETE {MAILBOX}/messages").check_returncode()
    bench.as_root("docker pause app-shop-web-1")
    say("noise", times=20_000)
    said = "Accepted publickey for alice from 192.0.2.66 port 1 ssh2"
    bench.as_root(f"systemd-cat --identifier=sshd-session echo '{said}'")
    # Takes the space without writing anything there.
    size, used = map(
        int, bench.as_root("df -B1 --output=size,used / | tail -1").split()
    )
    bench.as_root(f"fallocate --length {int(size * 0.85) - used} /var/tmp/filler")
    yield
    bench.as_root("docker unpause app-shop-web-1; rm -f /var/tmp/filler")


@pytest.mark.parametrize(
    ("subject", "says"),
    [
        ("Strange login on web1", "Someone logged in to web1"),
        ("App not healthy on web1", "shop on web1 does not answer 200"),
        ("Site down on web1", "https://shop.example.com/healthz of shop on web1"),
        ("Log lines left out on web1", "blog on web1 wrote more than"),
        ("Disk almost full on web1", "on web1 is 8"),
    ],
)
def test_M1_trouble_arrives_as_an_email_that_says_where(
    trouble: None, subject: str, says: str
) -> None:
    text = text_of(subject)
    print(text[:300])
    assert says in text
    assert "[no value]" not in text and "$labels" not in text


def test_M1_the_heartbeat_reaches_the_second_service() -> None:
    called = "sudo grep -c POST /srv/heartbeats.log"
    wait_for(lambda: bench.outside(called).returncode == 0, "heartbeat", PATIENCE)


def test_M3_both_websites_are_checked_every_minute_from_outside() -> None:
    token = "$(sudo grep -oP '^CHECKS_TOKEN=\\K.*' /etc/internet/grafana.env)"
    trusted = f'--cacert /etc/internet/ca.crt -H "Authorization: Bearer {token}"'
    found = {
        check["job"]: (check["target"], check["frequency"])
        for check in from_outside(f"{trusted} {CHECKS}")
    }
    assert found == {
        "web1/blog": ("https://blog.example.com/healthz", 60_000),
        "web1/shop": ("https://shop.example.com/healthz", 60_000),
    }


def test_M2_nobody_gets_into_grafana_without_the_owners_token() -> None:
    trusted = "--cacert /etc/internet/ca.crt -o /dev/null -w '%{http_code}'"
    for path in ("api/folders", "checks/api/v1/check/list"):
        asked = f"curl -sS {trusted} https://localhost:2300/{path}"
        assert bench.outside(asked).stdout == "401", path


def test_M6_apps_are_updated_while_grafana_is_away() -> None:
    bench.outside("sudo systemctl stop grafana").check_returncode()
    applied = bench.apply("--tags", "apps")
    bench.outside("sudo systemctl start grafana").check_returncode()
    assert applied.returncode == 0, applied.stdout[-3000:]
    assert "the alerts at Grafana are not" in applied.stdout


def test_M1_a_silent_server_is_reported() -> None:
    """The last test, because nothing arrives from here on."""
    healthy = 'vps_app_healthy{server="web1"}'
    assert wait_for(lambda: watched.numbers(healthy), "number")
    bench.outside(f"curl -sS -X DELETE {MAILBOX}/messages").check_returncode()
    bench.as_root("systemctl stop alloy")
    assert "Nothing arrived from web1" in text_of("No data on web1")
