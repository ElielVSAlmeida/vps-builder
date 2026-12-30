"""Grafana opens every website from another country, as often as the free plan allows (M3)."""

from dataclasses import dataclass

from vps_grafana.web import GrafanaError, Json, Web

MADE_BY = {"name": "made_by", "value": "vps-builder"}
IMPORTANT = 2  # how many are checked every minute
FREE_CHECKS = 100_000  # a month
MINUTES = 31 * 24 * 60  # in the longest month
LONGEST = 60  # minutes, set by Grafana


@dataclass(frozen=True)
class Website:
    """Example: Website("web1", "blog", "https://blog.example.com/healthz", True)"""

    server: str
    app: str
    address: str
    is_important: bool


def slow_interval(websites: int) -> int:
    """Minutes between two checks of the less important ones. Example: slow_interval(4) == 10

    Two websites every minute leave room for one more check every 5 minutes.
    """
    others = max(1, websites - IMPORTANT)
    minutes = min(LONGEST, 5 * others)
    if IMPORTANT * MINUTES + others * MINUTES / minutes > FREE_CHECKS:
        raise GrafanaError(
            f"{websites} websites are more than the free plan can check from outside"
        )
    return minutes


def as_check(website: Website, minutes: int, probe: int) -> Json:
    """The alerts tell the slow ones by the end of the job's name: see alerts/apps.yml."""
    job = f"{website.server}/{website.app}"
    return {
        "job": job if minutes == 1 else f"{job}/every-{minutes}-minutes",
        "target": website.address,
        "frequency": minutes * 60_000,
        "timeout": 10_000,
        "enabled": True,
        "basicMetricsOnly": True,
        "alertSensitivity": "none",
        "probes": [probe],
        "labels": [MADE_BY],
        "settings": {
            "http": {
                "method": "GET",
                "ipVersion": "Any",
                "noFollowRedirects": True,
                "validStatusCodes": [200],
            }
        },
    }


def plan(websites: list[Website], probe: int) -> dict[str, Json]:
    """Every check there should be, by the name of its job."""
    order = sorted(websites, key=lambda w: (not w.is_important, w.server, w.app))
    slow = slow_interval(len(websites))
    checks = [
        as_check(website, 1 if place < IMPORTANT else slow, probe)
        for place, website in enumerate(order)
    ]
    return {check["job"]: check for check in checks}


@dataclass(frozen=True)
class OutsideChecks:
    """Those that the owner made by hand have no label of ours, and stay as they are."""

    websites: list[Website]
    city: str

    name = "the checks from outside"

    def _probe(self, web: Web) -> int:
        probes = web.ask("GET", "/api/v1/probe/list").expect(200)
        cities = {probe["name"]: probe["id"] for probe in probes if probe["public"]}
        if self.city not in cities:
            raise GrafanaError(
                f"monitoring.checks_from is {self.city!r}, expected one of {sorted(cities)}"
            )
        return cities[self.city]

    def _wanted(self, web: Web) -> dict[str, Json]:
        return plan(self.websites, self._probe(web))

    @staticmethod
    def _found(web: Web) -> list[Json]:
        checks = web.ask("GET", "/api/v1/check/list").expect(200) or []
        return [check for check in checks if MADE_BY in check["labels"]]

    def is_there(self, web: Web) -> bool:
        wanted, found = self._wanted(web), self._found(web)
        by_job = {check["job"]: check for check in found}
        same = len(found) == len(wanted) and by_job.keys() == wanted.keys()
        return same and all(is_same(by_job[job], wanted[job]) for job in wanted)

    def send(self, web: Web) -> None:
        """What is too much goes first, so that it never adds up to more than is free."""
        wanted = self._wanted(web)
        for check in self._found(web):
            if not is_same(check, wanted.get(check["job"])):
                web.ask("DELETE", f"/api/v1/check/delete/{check['id']}").expect(200)
        there = {check["job"] for check in self._found(web)}
        for job in wanted.keys() - there:
            web.ask("POST", "/api/v1/check/add", wanted[job]).expect(200)


def is_same(found: Json, wanted: Json | None) -> bool:
    """Compares what matters, because Grafana fills in settings that we leave out."""
    if wanted is None:
        return False
    names = ("job", "target", "frequency", "enabled", "probes")
    return all(found.get(name) == wanted[name] for name in names)
