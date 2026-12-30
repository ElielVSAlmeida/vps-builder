"""M1 to M8: the server is watched, and somebody hears about it when something is wrong."""

from datetime import timedelta
from pathlib import Path
from typing import Any

import grafana_status
import pytest
from conftest import Server
from vps_grafana.alerts import HEARTBEAT, SOURCES
from vps_grafana.everything import Owner
from vps_grafana.settings import Settings
from vps_grafana.web import RealWeb

UNITS = "alloy.service vps-metrics.service"

# Reads the token on the server itself, because the server's log keeps every command.
ASK_FOR_LOGS = """python3 - <<'PYTHON'
import base64, ssl, urllib.error, urllib.request
trust = ssl.create_default_context()
if {authority!r}:
    trust.load_verify_locations(cadata={authority!r})
token = open("/etc/alloy/token").read().strip()
login = base64.b64encode(("{user}:" + token).encode()).decode()
headers = {{"Authorization": "Basic " + login}}
question = urllib.request.Request({address!r}, headers=headers)
try:
    print(urllib.request.urlopen(question, timeout=20, context=trust).status)
except urllib.error.HTTPError as answer:
    print(answer.code)
PYTHON"""


@pytest.fixture(scope="module")
def owner(settings: dict[str, Any], request: pytest.FixtureRequest) -> Settings:
    if "monitoring" not in settings:
        pytest.skip("the config repo has no monitoring: docs/setup.md, step 10")
    config: Path = request.config.getoption("--config-folder")
    return Settings.of(settings, config)


@pytest.fixture(scope="module")
def grafana(owner: Settings) -> RealWeb:
    address = owner.monitoring["grafana_url"]
    return RealWeb(address, owner.tokens.grafana, owner.authority)


def test_M1_the_collector_runs_and_starts_at_boot(
    server: Server, owner: Settings
) -> None:
    for question, answer in (("is-active", "active"), ("is-enabled", "enabled")):
        states = server.as_root(f"systemctl {question} {UNITS} || true")
        assert states.splitlines() == [answer] * len(UNITS.split()), UNITS


@pytest.mark.parametrize(
    ("source", "query"),
    [
        ("metrics", 'count({{server="{name}"}})'),
        # Every check of bin/verify logs in, so there is always something new to send.
        ("logs", 'sum(count_over_time({{server="{name}"}}[5m]))'),
    ],
)
def test_M1_grafana_heard_from_the_server_in_the_last_5_minutes(
    settings: dict[str, Any], grafana: RealWeb, source: str, query: str
) -> None:
    asked = query.format(name=settings["inventory_hostname"])
    found = grafana_status.count(grafana, SOURCES[source], asked)
    assert found > 0, "see 'journalctl -u alloy' on the server"


def test_M2_the_servers_token_can_only_send(server: Server, owner: Settings) -> None:
    """Whoever takes over the server could otherwise read the logs of all the others."""
    shown = server.as_root("stat -c '%a %U:%G' /etc/alloy/token")
    assert shown == "600 root:root"
    logs = owner.monitoring["logs"]
    address = logs["url"].removesuffix("push") + "labels"
    ask = ASK_FOR_LOGS.format(
        address=address, user=logs["user"], authority=owner.authority
    )
    assert server.as_root(ask) in ("401", "403"), "make a token that can only write"


def test_M8_alerts_dashboards_and_checks_are_as_in_this_repo(owner: Settings) -> None:
    """Also nothing changed by hand, because the next bin/apply would undo that."""
    assert Owner.of(owner).differences() == [], "run bin/apply"


def test_M1_grafana_looks_at_every_alert(server: Server, grafana: RealWeb) -> None:
    assert grafana_status.broken_alerts(grafana, server.now()) == {}


def test_M1_messages_get_through(server: Server, grafana: RealWeb) -> None:
    """Without the heartbeat, nobody would notice that the alerts themselves stopped."""
    assert grafana_status.undelivered(grafana) == {}
    last = grafana_status.last_message(grafana, HEARTBEAT)
    assert (
        last
    ), "Grafana never called Healthchecks.io. After the first bin/apply, wait 5 minutes"
    assert server.now() - last < timedelta(minutes=15)
