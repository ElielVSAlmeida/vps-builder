"""Turns the short files in dashboards/ into Grafana's long form."""

from pathlib import Path

import yaml
from vps_grafana.things import FOLDER, Dashboard
from vps_grafana.web import Json

DASHBOARDS = Path(__file__).parent.parent / "dashboards"
WIDTH = 24  # of the screen, in Grafana's columns
METRICS = {"type": "prometheus", "uid": "grafanacloud-prom"}
LOGS = {"type": "loki", "uid": "grafanacloud-logs"}
# How Grafana calls each way to show something, and how high it is.
KINDS = {
    "lines": ("timeseries", 8),
    "number": ("stat", 5),
    "yes_or_no": ("stat", 5),
    "log": ("logs", 12),
}
ANSWERS = {"1": {"text": "yes", "color": "green"}, "0": {"text": "NO", "color": "red"}}


def choice(name: str) -> Json:
    """A field above the charts. "All" is chosen until the owner chooses."""
    if name == "search":
        return {"name": name, "type": "textbox", "query": ""}
    known = '{server=~"$server", app!="_web"}' if name == "app" else ""
    question = f"label_values(vps_container_running{known}, {name})"
    return {
        "name": name,
        "type": "query",
        "datasource": METRICS,
        "query": {"query": question, "refId": name},
        "refresh": 2,
        "includeAll": True,
        "multi": True,
        "current": {"text": "All", "value": "$__all"},
    }


def steps(entry: Json) -> list[Json]:
    """Colors for a number. They come with the number itself, never alone."""
    if "worse_above" in entry:
        colors, limits = ("green", "orange", "red"), entry["worse_above"]
    elif "worse_below" in entry:
        colors, limits = ("red", "orange", "green"), entry["worse_below"][::-1]
    else:
        colors, limits = ("text",), []
    return [
        {"color": color, "value": limit}
        for color, limit in zip(colors, [None, *limits], strict=True)
    ]


def numbers_look(entry: Json) -> Json:
    is_answer = entry["shows"] == "yes_or_no"
    return {
        "defaults": {
            "unit": entry.get("unit", "none"),
            "decimals": 0,
            "mappings": [{"type": "value", "options": ANSWERS}] if is_answer else [],
            "color": {"mode": "thresholds"},
            "thresholds": {"mode": "absolute", "steps": steps(entry)},
        }
    }


def lines_look(entry: Json) -> Json:
    """An app has the same color everywhere, also when another one is hidden."""
    return {
        "defaults": {
            "unit": entry.get("unit", "short"),
            "min": 0,
            "color": {"mode": "palette-classic-by-name"},
            "custom": {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never"},
        }
    }


def panel(entry: Json, place: dict[str, int], number: int) -> Json:
    kind, _ = KINDS[entry["shows"]]
    shown = {"id": number, "type": kind, "title": entry["title"], "gridPos": place}
    query = {"refId": "A", "expr": entry["query"]}
    if kind == "logs":
        newest_first = {
            "showTime": True,
            "wrapLogMessage": True,
            "sortOrder": "Descending",
        }
        return {
            **shown,
            "datasource": LOGS,
            "targets": [query],
            "options": newest_first,
        }
    query |= {"legendFormat": entry["name"], "instant": kind == "stat"}
    query["range"] = kind != "stat"
    look, options = lines_look(entry), {"tooltip": {"mode": "multi", "sort": "desc"}}
    if kind == "stat":
        look = numbers_look(entry)
        options = {
            "colorMode": "value",
            "graphMode": "none",
            "textMode": "value_and_name",
        }
    return {
        **shown,
        "datasource": METRICS,
        "targets": [query],
        "fieldConfig": look,
        "options": options,
    }


def panels(rows: list[list[Json]]) -> list[Json]:
    """Those in one row share its width."""
    found: list[Json] = []
    top = 0
    for row in rows:
        width, height = WIDTH // len(row), max(KINDS[e["shows"]][1] for e in row)
        for place, entry in enumerate(row):
            where = {"x": place * width, "y": top, "w": width, "h": height}
            found.append(panel(entry, where, len(found) + 1))
        top += height
    return found


def read(file: Path) -> Dashboard:
    """Example: read(DASHBOARDS / "apps.yml").content["title"]"""
    page = yaml.safe_load(file.read_text())
    return Dashboard(
        {
            "uid": f"{FOLDER}-{file.stem}",
            "title": page["title"],
            "editable": False,
            "refresh": "1m",
            "time": {"from": "now-6h", "to": "now"},
            "templating": {"list": [choice(name) for name in page["choices"]]},
            "panels": panels(page["rows"]),
        }
    )
