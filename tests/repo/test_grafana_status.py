"""M1: bin/verify notices when Grafana stopped looking, or when its messages get lost."""

from datetime import UTC, datetime
from typing import Any

import grafana_status
import pytest
from vps_grafana.web import Answer, Json

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
FINE = {
    "name": "Site down",
    "folderUid": "vps-builder",
    "health": "ok",
    "lastEvaluation": "2026-01-01T11:59:30.123456789Z",
}


class FakeStatus:
    """Answers every question with the same content."""

    def __init__(self, content: Json) -> None:
        self._content = content

    def ask(self, method: str, path: str, content: Json = None) -> Answer:
        return Answer(200, self._content)


def rules(*found: dict[str, Any]) -> FakeStatus:
    return FakeStatus({"data": {"groups": [{"rules": list(found)}]}})


def receivers(**way: str) -> FakeStatus:
    others = {"name": "of-the-owner", "integrations": [{"lastNotifyAttemptError": "x"}]}
    return FakeStatus(
        [others, {"name": "vps-builder-heartbeat", "integrations": [way]}]
    )


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({}, ""),
        ({"isPaused": True}, "is paused"),
        (
            {"health": "error", "lastError": "no source"},
            "cannot be answered: no source",
        ),
        (
            {"lastEvaluation": "2026-01-01T11:40:00Z"},
            "was last looked at 2026-01-01T11:40:00Z",
        ),
    ],
)
def test_M1_an_alert_that_nobody_looks_at_is_reported(
    change: dict[str, Any], problem: str
) -> None:
    found = grafana_status.broken_alerts(rules({**FINE, **change}), NOW)
    assert found == ({"Site down": problem} if problem else {})


def test_M1_no_alerts_at_all_is_no_pass() -> None:
    of_the_owner = {**FINE, "folderUid": "other"}
    found = grafana_status.broken_alerts(rules(of_the_owner), NOW)
    assert found == {"every alert": "is missing"}


def test_M1_only_our_own_lost_messages_are_reported() -> None:
    sent = {"lastNotifyAttempt": "2026-01-01T11:59:46.682Z"}
    assert grafana_status.undelivered(receivers(**sent)) == {}
    lost = receivers(**sent, lastNotifyAttemptError="refused")
    assert grafana_status.undelivered(lost) == {"vps-builder-heartbeat": "refused"}


def test_M1_a_heartbeat_that_never_came_is_no_time() -> None:
    ask = grafana_status.last_message
    never = receivers(lastNotifyAttempt="0001-01-01T00:00:00.000Z")
    assert ask(never, "vps-builder-heartbeat") is None
    once = receivers(lastNotifyAttempt="2026-01-01T11:59:46.682Z")
    assert ask(once, "vps-builder-heartbeat") == datetime(
        2026, 1, 1, 11, 59, 46, tzinfo=UTC
    )
    assert ask(once, "vps-builder-email") is None


def test_M1_an_answer_without_numbers_counts_as_nothing() -> None:
    def said(values: list[Any]) -> FakeStatus:
        return FakeStatus(
            {"results": {"A": {"frames": [{"data": {"values": values}}]}}}
        )

    assert grafana_status.count(said([]), "grafanacloud-prom", "up") == 0
    assert (
        grafana_status.count(said([[1767268800000], [42]]), "grafanacloud-prom", "up")
        == 42
    )
