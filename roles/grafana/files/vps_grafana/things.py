"""What can exist in Grafana: how to look at it, and how to send it."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from vps_grafana.web import Json, Web

FOLDER = "vps-builder"


class Thing(Protocol):
    @property
    def name(self) -> str:
        """For people. Example: the alerts about apps"""

    def is_there(self, web: Web) -> bool:
        """Whether Grafana has it, exactly as it should be."""

    def send(self, web: Web) -> None:
        """Create or replace it."""


def has(found: Json, wanted: Json) -> bool:
    """Whether everything wanted was found. Grafana adds numbers and dates of its own.

    Example: has({"id": 7, "title": "Disk"}, {"title": "Disk"})
    """
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(
            has(found.get(name), value) for name, value in wanted.items()
        )
    if isinstance(wanted, list):
        return (
            isinstance(found, list)
            and len(found) == len(wanted)
            and all(map(has, found, wanted))
        )
    return found == wanted


@dataclass(frozen=True)
class Folder:
    """Everything of ours is in it, so the rest of the account stays as it is."""

    name = "the folder"

    def is_there(self, web: Web) -> bool:
        return web.ask("GET", f"/api/folders/{FOLDER}").status == 200

    def send(self, web: Web) -> None:
        folder = {"uid": FOLDER, "title": FOLDER}
        web.ask("POST", "/api/folders", folder).expect(200)


@dataclass(frozen=True)
class ContactPoint:
    """Who gets a message, and how."""

    uid: str
    kind: str
    settings: Json
    tells_when_over: bool

    PLACE = "/api/v1/provisioning/contact-points"

    @property
    def name(self) -> str:
        return f"the contact point {self.uid}"

    def _wanted(self) -> Json:
        return {
            "uid": self.uid,
            "name": self.uid,
            "type": self.kind,
            "settings": self.settings,
            "disableResolveMessage": not self.tells_when_over,
        }

    def _found(self, web: Web) -> Json:
        points = web.ask("GET", self.PLACE).expect(200)
        return next((point for point in points if point["uid"] == self.uid), None)

    def is_there(self, web: Web) -> bool:
        return has(self._found(web), self._wanted())

    def send(self, web: Web) -> None:
        if self._found(web) is None:
            web.ask("POST", self.PLACE, self._wanted()).expect(202)
        else:
            place = f"{self.PLACE}/{self.uid}"
            web.ask("PUT", place, self._wanted()).expect(202)


@dataclass(frozen=True)
class AlertGroup:
    """All alerts of one file."""

    title: str
    rules: list[Json]

    @property
    def name(self) -> str:
        return f"the alerts in {self.title}.yml"

    @property
    def _place(self) -> str:
        return f"/api/v1/provisioning/folder/{FOLDER}/rule-groups/{self.title}"

    def _wanted(self) -> Json:
        return {
            "title": self.title,
            "folderUid": FOLDER,
            "interval": 60,
            "rules": self.rules,
        }

    def is_there(self, web: Web) -> bool:
        found = web.ask("GET", self._place)
        return found.status == 200 and has(found.content, self._wanted())

    def send(self, web: Web) -> None:
        web.ask("PUT", self._place, self._wanted()).expect(200)


@dataclass(frozen=True)
class Dashboard:
    """Example: Dashboard({"uid": "vps-builder-apps", "title": "All apps", ...})"""

    content: Json

    @property
    def name(self) -> str:
        return f"the dashboard \"{self.content['title']}\""

    def is_there(self, web: Web) -> bool:
        found = web.ask("GET", f"/api/dashboards/uid/{self.content['uid']}")
        return found.status == 200 and has(found.content["dashboard"], self.content)

    def send(self, web: Web) -> None:
        wanted = {"dashboard": self.content, "folderUid": FOLDER, "overwrite": True}
        web.ask("POST", "/api/dashboards/db", wanted).expect(200)


def missing(things: Iterable[Thing], web: Web) -> list[Thing]:
    """Those that Grafana does not have, or has differently."""
    return [thing for thing in things if not thing.is_there(web)]
