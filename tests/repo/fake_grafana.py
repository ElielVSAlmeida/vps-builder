"""Both of the owner's services in memory, with what they add to an answer by themselves."""

from copy import deepcopy
from typing import Any

from vps_grafana.web import Answer, Json

PROBES = [
    {"id": 7, "name": "Frankfurt", "public": True},
    {"id": 9, "name": "Tokyo", "public": True},
]


class FakeGrafana:
    def __init__(self) -> None:
        self.kept: dict[str, Json] = {}
        self.points: list[dict[str, Any]] = [{"uid": "of-the-owner", "type": "email"}]
        self.sent: list[str] = []

    def ask(self, method: str, path: str, content: Json = None) -> Answer:
        content = deepcopy(content)
        if method != "GET":
            self.sent.append(f"{method} {path}")
        if "contact-points" in path:
            return self._contact_point(method, path, content)
        if method == "GET":
            found = self.kept.get(path)
            return Answer(200, found) if found else Answer(404, {"message": "gone"})
        self._keep(path, content)
        return Answer(200, {})

    def _contact_point(self, method: str, path: str, content: Json) -> Answer:
        if method == "GET":
            return Answer(200, self.points)
        self.points = [p for p in self.points if p["uid"] != content["uid"]]
        self.points.append({**content, "provenance": "api"})
        return Answer(202, {})

    def _keep(self, path: str, content: Json) -> None:
        if path == "/api/folders":
            self.kept[f"{path}/{content['uid']}"] = {**content, "id": 1}
        elif path == "/api/dashboards/db":
            board = {**content["dashboard"], "id": 4, "version": 2}
            place = f"/api/dashboards/uid/{board['uid']}"
            self.kept[place] = {"dashboard": board, "meta": {}}
        else:
            rules = [{**rule, "id": 5, "orgID": 1} for rule in content["rules"]]
            self.kept[path] = {**content, "rules": rules}


class FakeChecks:
    """Synthetic Monitoring. It fills in settings that were left out."""

    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.most_a_month = 0.0
        self._last = 0

    def by_hand(self, job: str) -> None:
        """A check that the owner made on the website."""
        self._add({"job": job, "labels": [], "frequency": 3_600_000})

    def ask(self, method: str, path: str, content: Json = None) -> Answer:
        if path.endswith("/probe/list"):
            return Answer(200, PROBES)
        if path.endswith("/check/list"):
            return Answer(200, self.checks or None)
        if method == "DELETE":
            gone = int(path.rsplit("/", 1)[1])
            self.checks = [check for check in self.checks if check["id"] != gone]
            return Answer(200, {"msg": "check deleted"})
        self._add(content)
        return Answer(200, {})

    def _add(self, check: dict[str, Any]) -> None:
        self._last += 1
        self.checks.append({**check, "id": self._last, "tenantId": 3})
        self.most_a_month = max(self.most_a_month, self.checks_a_month())

    def checks_a_month(self) -> float:
        ours = [check for check in self.checks if check["labels"]]
        return sum(31 * 24 * 3_600_000 / check["frequency"] for check in ours)
