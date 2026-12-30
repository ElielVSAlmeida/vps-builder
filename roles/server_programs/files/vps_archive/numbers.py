"""The numbers of this moment, as the collector sends them to Grafana."""

import re
from pathlib import Path

from vps_deploy.web import NoAnswer, Web

COLLECTOR = "http://127.0.0.1:12345"
SERVER = f"{COLLECTOR}/api/v0/component/prometheus.exporter.unix.server/metrics"
VISITS = f"{COLLECTOR}/metrics"
# Written by vps-metrics. The collector has these too, so only used without it.
APPS = Path("/run/vps-metrics/server.prom")
LINE = re.compile(r"^([a-zA-Z_:][\w:]*(?:\{.*\})?) (\S+)$")


def parse(text: str) -> dict[str, float]:
    """Prometheus' text format. Example: parse("up 1") == {"up": 1.0}"""
    found = {}
    for line in text.splitlines():
        if matched := LINE.match(line):
            found[matched[1]] = float(matched[2])
    return found


class Numbers:
    """Example: Numbers(RealWeb()).read()"""

    def __init__(self, web: Web, apps: Path = APPS) -> None:
        self._web = web
        self._apps = apps

    def read(self) -> dict[str, float]:
        """Without the collector, at least those about the apps (M6)."""
        try:
            found = parse(self._web.ask("GET", SERVER, {}).body)
            visits = parse(self._web.ask("GET", VISITS, {}).body)
        except NoAnswer:
            return parse(self._apps.read_text())
        return found | {k: v for k, v in visits.items() if k.startswith("web_")}
