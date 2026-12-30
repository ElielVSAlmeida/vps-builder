"""M1, M3, M8: what bin/apply sends to the owner's services, and what bin/verify misses there."""

import re
from pathlib import Path

import pytest
import yaml
from conftest import PROJECT
from fake_grafana import FakeChecks, FakeGrafana
from vps_grafana import alerts, checks
from vps_grafana.checks import OutsideChecks, Website
from vps_grafana.everything import Owner
from vps_grafana.settings import Settings, Tokens, websites
from vps_grafana.web import GrafanaError

DESIGN = PROJECT / "docs/superpowers/specs/2026-12-29-monitoring-design.md"
MONTH = 31 * 24 * 60


def sites(count: int, important: int = 0) -> list[Website]:
    return [
        Website(
            "web1", f"app{n}", f"https://app{n}.example.com/", n >= count - important
        )
        for n in range(count)
    ]


def settings(websites: list[Website]) -> Settings:
    return Settings(
        {"email": "owner@example.com", "checks_from": "Tokyo"},
        Tokens("", ""),
        "https://example.com/heartbeat",
        ["web1", "web2.eu"],
        websites,
        "",
    )


@pytest.fixture
def grafana() -> FakeGrafana:
    return FakeGrafana()


@pytest.fixture
def outside() -> FakeChecks:
    return FakeChecks()


def test_M8_a_second_run_has_nothing_to_send(
    grafana: FakeGrafana, outside: FakeChecks
) -> None:
    owner = Owner(settings(sites(3)), grafana, outside)
    everything = owner.differences()
    assert owner.update() == everything
    grafana.sent.clear()
    assert owner.differences() == owner.update() == []
    assert grafana.sent == []


def test_M8_a_change_by_hand_is_seen_and_undone(
    grafana: FakeGrafana, outside: FakeChecks
) -> None:
    owner = Owner(settings(sites(3)), grafana, outside)
    owner.update()
    group = grafana.kept["/api/v1/provisioning/folder/vps-builder/rule-groups/server"]
    group["rules"][0]["for"] = "9h"
    grafana.points[1]["settings"]["addresses"] = "stranger@example.com"
    outside.checks[0]["enabled"] = False
    seen = [
        "the contact point vps-builder-email",
        "the alerts in server.yml",
        "the checks from outside",
    ]
    assert owner.differences() == seen
    assert owner.update() == seen
    assert owner.differences() == []


def test_M8_the_owners_other_settings_stay(
    grafana: FakeGrafana, outside: FakeChecks
) -> None:
    outside.by_hand("made by the owner")
    owner = Owner(settings(sites(3)), grafana, outside)
    owner.update()
    assert {"uid": "of-the-owner", "type": "email"} in grafana.points
    assert "made by the owner" in [check["job"] for check in outside.checks]


@pytest.mark.parametrize(
    ("count", "slow"),
    [(1, []), (2, []), (3, [5]), (4, [10] * 2), (5, [15] * 3), (6, [20] * 4)],
)
def test_M3_two_websites_every_minute_and_the_others_share_the_rest(
    count: int, slow: list[int]
) -> None:
    plan = checks.plan(sites(count), probe=7)
    minutes = [check["frequency"] / 60_000 for check in plan.values()]
    assert minutes == [1] * min(count, 2) + slow
    assert sum(MONTH / m for m in minutes) <= 100_000


def test_M3_the_owner_says_which_two_are_important() -> None:
    plan = checks.plan(sites(4, important=2), probe=7)
    often = [job for job, check in plan.items() if check["frequency"] == 60_000]
    assert often == ["web1/app2", "web1/app3"]


def test_M3_more_websites_than_are_free_are_refused() -> None:
    assert len(checks.plan(sites(16), probe=7)) == 16
    with pytest.raises(GrafanaError, match="17 websites are more than the free plan"):
        checks.plan(sites(17), probe=7)


def test_M3_changing_the_websites_never_takes_more_than_is_free(
    outside: FakeChecks,
) -> None:
    for count in (2, 6, 3, 16, 1):
        OutsideChecks(sites(count), "Tokyo").send(outside)
        assert len(outside.checks) == count
        assert OutsideChecks(sites(count), "Tokyo").is_there(outside)
    assert outside.most_a_month <= 100_000


def test_M3_an_unknown_city_is_refused(outside: FakeChecks) -> None:
    with pytest.raises(
        GrafanaError, match=r"'Paris', expected one of \['Frankfurt', 'Tokyo'\]"
    ):
        OutsideChecks(sites(1), "Paris").is_there(outside)


def test_P9_a_staging_copy_and_secrets_are_no_websites(tmp_path: Path) -> None:
    app = {"domains": ["shop.example.com", "www.example.com"], "health": "/up"}
    (tmp_path / "shop.yml").write_text(yaml.safe_dump(app))
    (tmp_path / "copy.yml").write_text(yaml.safe_dump({**app, "login": {"user": "me"}}))
    (tmp_path / "shop.sops.yml").write_text(yaml.safe_dump({"key": "ENC[]"}))
    shop = Website(tmp_path.name, "shop", "https://shop.example.com/up", False)
    assert websites(tmp_path) == [shop]


def every_alert() -> list[alerts.Alert]:
    words = {"SLOW_MINUTES": "6m"}
    files = sorted(alerts.ALERTS.glob("*.yml"))
    return [alert for file in files for alert in alerts.read_file(file, words)]


def test_M1_every_alert_of_the_design_exists() -> None:
    table = DESIGN.read_text().split("### Alerts")[1].split("One problem gives")[0]
    promised = set(re.findall(r"^\| ([A-Z][^|]+?) \|", table, re.M)) - {"Alert"}
    assert promised, "found no table, so this test checks nothing"
    assert promised | {"Still working"} == {alert.name for alert in every_alert()}


def test_M1_every_alert_says_where_it_is_and_uses_labels_it_has() -> None:
    for alert in every_alert():
        used = set(re.findall(r"\$labels\.(\w+)", alert.says))
        assert "server" in used or alert.name == "Still working", alert.name
        assert all(label in alert.query for label in used), alert.name


def test_M1_two_alerts_never_replace_each_other() -> None:
    found = every_alert()
    assert len({alert.uid for alert in found}) == len(found)
    assert all(len(alert.uid) <= 40 for alert in found), "Grafana's limit"


def test_M1_healthchecks_never_waits_longer_than_the_guide_says() -> None:
    """Found on 2026-12-29: Grafana often called every 10 minutes instead of every 5.

    It looks once per group_interval, and calls when the last call is older than
    repeat_interval. If both are the same, a call that took a moment is just too young.
    """
    guide = (PROJECT / "docs/setup.md").read_text()
    period = re.search(r"\*\*period of (\d+) minutes\*\*", guide)
    assert period, "NOT TESTED"
    how_often = alerts.message_settings("heartbeat")
    look, repeat = (
        int(how_often[name].removesuffix("m"))
        for name in ("group_interval", "repeat_interval")
    )
    assert repeat + look <= int(period[1])


def test_M1_only_servers_of_the_config_repo_can_be_silent() -> None:
    rules = alerts.groups(["web1", "web2.eu"], 5)[-1].rules
    assert 'server=~"web1|web2[.]eu"' in rules[0]["data"][0]["model"]["expr"]


def test_M1_the_parts_of_the_guide_that_alerts_name_exist() -> None:
    """Found on 2026-12-29: two alerts sent the owner to a part that was never written."""
    guide = (PROJECT / "docs/setup.md").read_text()
    says = " ".join(alert.says for alert in every_alert())
    named = re.findall(r'follow "([^"]+)" in docs/setup\.md', says)
    assert len(named) >= 2, "NOT TESTED"
    assert [part for part in named if f"\n### {part}\n" not in guide] == []
