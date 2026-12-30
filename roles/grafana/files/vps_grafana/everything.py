"""All that should be in the owner's two services, in the order in which to create it."""

from vps_grafana import alerts, dashboards
from vps_grafana.checks import OutsideChecks, slow_interval
from vps_grafana.settings import Settings
from vps_grafana.things import Folder, Thing, missing
from vps_grafana.web import RealWeb, Web


def in_grafana(settings: Settings) -> list[Thing]:
    slow = slow_interval(len(settings.websites))
    return [
        Folder(),
        *alerts.contact_points(settings.monitoring["email"], settings.heartbeat),
        *alerts.groups(settings.servers, slow),
        *map(dashboards.read, sorted(dashboards.DASHBOARDS.glob("*.yml"))),
    ]


class Owner:
    """The owner's accounts. Example: Owner.of(settings).differences()"""

    def __init__(self, settings: Settings, grafana: Web, checks: Web) -> None:
        outside = OutsideChecks(settings.websites, settings.monitoring["checks_from"])
        self._parts: list[tuple[Web, list[Thing]]] = [
            (grafana, in_grafana(settings)),
            (checks, [outside]),
        ]

    @classmethod
    def of(cls, settings: Settings) -> "Owner":
        address, trust = settings.monitoring, settings.authority
        return cls(
            settings,
            RealWeb(address["grafana_url"], settings.tokens.grafana, trust),
            RealWeb(address["checks_url"], settings.tokens.checks, trust),
        )

    def differences(self) -> list[str]:
        """What is missing there, or was changed by hand."""
        return [
            thing.name for web, things in self._parts for thing in missing(things, web)
        ]

    def update(self) -> list[str]:
        """Send only that. An alert that is sent again would start from the beginning."""
        sent = []
        for web, things in self._parts:
            for thing in things:
                if not thing.is_there(web):
                    thing.send(web)
                    sent.append(thing.name)
        return sent
