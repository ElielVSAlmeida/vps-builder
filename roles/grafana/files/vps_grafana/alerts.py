"""Turns the short files in alerts/ into Grafana's long form."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from vps_grafana.things import FOLDER, AlertGroup, ContactPoint
from vps_grafana.web import Json

ALERTS = Path(__file__).parent.parent / "alerts"
EMAIL = f"{FOLDER}-email"
HEARTBEAT = f"{FOLDER}-heartbeat"
# So in every account at Grafana Cloud.
SOURCES = {"metrics": "grafanacloud-prom", "logs": "grafanacloud-logs"}

SUBJECT = (
    "{{ if not .Alerts.Firing }}Over: {{ end }}{{ .CommonLabels.alertname }}"
    "{{ with .CommonLabels.server }} on {{ . }}{{ end }}"
)
MESSAGE = (
    "{{ range .Alerts.Firing }}{{ .Annotations.summary }}\n\n{{ end }}"
    "{{ range .Alerts.Resolved }}This is over: {{ .Annotations.summary }}\n\n{{ end }}"
)


@dataclass(frozen=True)
class Alert:
    """One entry of a file."""

    name: str
    source: str
    query: str
    says: str
    wait: str
    limit: tuple[str, float]

    @classmethod
    def read(cls, entry: dict[str, Json]) -> "Alert":
        above = "above" in entry
        limit = ("gt", entry["above"]) if above else ("lt", entry["below"])
        query, says = entry["query"].strip(), entry["says"].strip()
        return cls(entry["name"], entry["source"], query, says, entry["for"], limit)

    @property
    def uid(self) -> str:
        """The same every time, so that sending it again does not start it again."""
        return f"vps-{re.sub('[^a-z]+', '-', self.name.lower())}"


def read_file(file: Path, words: dict[str, str]) -> list[Alert]:
    """Words in capitals stand for what depends on the config repo."""
    text = file.read_text()
    for word, value in words.items():
        text = text.replace(word, value)
    return [Alert.read(entry) for entry in yaml.safe_load(text)]


def question(alert: Alert) -> Json:
    """What to ask the source, for this moment only."""
    query = alert.query
    how = {"instant": True} if alert.source == "metrics" else {"queryType": "instant"}
    return {
        "refId": "value",
        "datasourceUid": SOURCES[alert.source],
        "relativeTimeRange": {"from": 600, "to": 0},
        "model": {"refId": "value", "expr": query, **how},
    }


def comparison(alert: Alert) -> Json:
    direction, number = alert.limit
    wrong = {"evaluator": {"type": direction, "params": [number]}}
    return {
        "refId": "wrong",
        "datasourceUid": "__expr__",
        "model": {
            "refId": "wrong",
            "type": "threshold",
            "expression": "value",
            "conditions": [wrong],
        },
    }


def message_settings(group: str) -> Json:
    """The rule names who gets it, so the owner's own settings in Grafana stay as they are."""
    if group == "heartbeat":
        # Grafana looks once per group_interval whether the last call is older than
        # repeat_interval. So this is a call every 5 minutes at the latest. With 5m for
        # both, the last call was often a moment too young, and 10 minutes passed.
        often = {"group_interval": "1m", "repeat_interval": "4m"}
        return {"receiver": HEARTBEAT, "group_wait": "10s", **often}
    seldom = {"group_interval": "5m", "repeat_interval": "12h"}
    return {
        "receiver": EMAIL,
        "group_by": ["server"],
        "group_wait": "30s",
        **seldom,
    }


def as_rule(alert: Alert, group: str) -> Json:
    """If the question itself fails, everything stays as it is, but the heartbeat stops.

    What comes and goes stays one problem until it was gone for 10 minutes.
    """
    comes_and_goes = group in ("apps", "server")
    return {
        "uid": alert.uid,
        "title": alert.name,
        "ruleGroup": group,
        "folderUID": FOLDER,
        "condition": "wrong",
        "data": [question(alert), comparison(alert)],
        "for": alert.wait,
        "keep_firing_for": "10m" if comes_and_goes else "0s",
        "noDataState": "OK",
        "execErrState": "OK" if group == "heartbeat" else "KeepLast",
        "annotations": {"summary": alert.says},
        "notification_settings": message_settings(group),
    }


def groups(servers: list[str], slow_minutes: int) -> list[AlertGroup]:
    """Example: groups(["web1", "web2"], 5)"""
    words = {
        "SERVERS": "|".join(server.replace(".", "[.]") for server in servers),
        # Long enough for a second check, which has to fail too.
        "SLOW_MINUTES": f"{slow_minutes + 1}m",
    }
    found = []
    for file in sorted(ALERTS.glob("*.yml")):
        rules = [as_rule(alert, file.stem) for alert in read_file(file, words)]
        found.append(AlertGroup(file.stem, rules))
    return found


def contact_points(email: str, heartbeat: str) -> list[ContactPoint]:
    letter = {
        "addresses": email,
        "singleEmail": True,
        "subject": SUBJECT,
        "message": MESSAGE,
    }
    call = {"url": heartbeat, "httpMethod": "POST"}
    return [
        ContactPoint(EMAIL, "email", letter, tells_when_over=True),
        ContactPoint(HEARTBEAT, "webhook", call, tells_when_over=False),
    ]
