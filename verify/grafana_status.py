"""What Grafana says about the alerts and the messages of this repo."""

import re
from datetime import datetime, timedelta

from vps_grafana.things import FOLDER
from vps_grafana.web import Json, Web

RULES = "/api/prometheus/grafana/api/v1/rules"
RECEIVERS = "/api/alertmanager/grafana/config/api/v1/receivers"
NEVER = "0001-"  # how Grafana writes that it has not sent anything yet
PATIENCE = timedelta(minutes=10)


def when(written: str) -> datetime:
    """Grafana writes more digits of a second than Python reads."""
    return datetime.fromisoformat(re.sub(r"\.\d+", "", written))


def problem_of(rule: Json, now: datetime) -> str:
    """Empty if Grafana looked at this alert in the last minutes, and could answer it."""
    if rule.get("isPaused"):
        return "is paused"
    if rule["health"] != "ok":
        return f"cannot be answered: {rule.get('lastError', rule['health'])}"
    if now - when(rule["lastEvaluation"]) > PATIENCE:
        return f"was last looked at {rule['lastEvaluation']}"
    return ""


def broken_alerts(grafana: Web, now: datetime) -> dict[str, str]:
    """Example: broken_alerts(grafana, now) == {"Site down": "is paused"}"""
    groups = grafana.ask("GET", RULES).expect(200)["data"]["groups"]
    ours = [
        rule
        for group in groups
        for rule in group["rules"]
        if rule["folderUid"] == FOLDER
    ]
    if not ours:
        return {"every alert": "is missing"}
    found = {rule["name"]: problem_of(rule, now) for rule in ours}
    return {name: problem for name, problem in found.items() if problem}


def undelivered(grafana: Web) -> dict[str, str]:
    """The ways to tell the owner whose last message did not get through."""
    receivers = grafana.ask("GET", RECEIVERS).expect(200)
    return {
        receiver["name"]: way["lastNotifyAttemptError"]
        for receiver in receivers
        for way in receiver["integrations"]
        if receiver["name"].startswith(FOLDER) and way.get("lastNotifyAttemptError")
    }


def last_message(grafana: Web, name: str) -> datetime | None:
    """Example: last_message(grafana, "vps-builder-heartbeat")"""
    for receiver in grafana.ask("GET", RECEIVERS).expect(200):
        for way in receiver["integrations"] if receiver["name"] == name else []:
            sent = way["lastNotifyAttempt"]
            return None if sent.startswith(NEVER) else when(sent)
    return None


def count(grafana: Web, source: str, query: str) -> float:
    """The answer to a question about this moment, or 0. Example: count(grafana, "grafanacloud-prom", "up")"""
    how = {"instant": True, "queryType": "instant"}
    asked = {"refId": "A", "datasource": {"uid": source}, "expr": query, **how}
    sent = {"from": "now-5m", "to": "now", "queries": [asked]}
    frames = grafana.ask("POST", "/api/ds/query", sent).expect(200)["results"]["A"][
        "frames"
    ]
    values = [column for frame in frames for column in frame["data"]["values"][1:]]
    return float(sum(sum(column) for column in values))
