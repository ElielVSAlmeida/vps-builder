"""What this server remembers about releases. It decides which version runs."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from vps_deploy.files import write_in_one_step
from vps_deploy.registry import longer_wait
from vps_deploy.settings import App
from vps_deploy.track import Track

FILE = Path("/var/lib/vps-deploy/state.json")


class State:
    """Example: State(FILE).track(app, "release").current"""

    def __init__(self, file: Path) -> None:
        self._file = file

    def track(self, app: App, tag: str) -> Track:
        """Starts again when the app gets its image from another place."""
        found = self._read("tracks").get(app.name, {}).get(tag)
        if not found or found["image"] != app.image:
            return Track(app.image)
        return Track.parse(found)

    def save(self, app: App, tag: str, track: Track) -> None:
        tracks = self._read("tracks")
        tracks.setdefault(app.name, {})[tag] = track.as_json()
        self._write("tracks", tracks)

    def kept_images(self, apps: list[App]) -> set[str]:
        """Everything that must stay on the server, as IMAGE@DIGEST (P5)."""
        tracks = [self.track(app, tag) for app in apps for tag in app.tags]
        kept = [(track.image, release) for track in tracks for release in track.kept]
        kept += [(track.image, track.starting) for track in tracks if track.starting]
        return {f"{image}@{release.digest}" for image, release in kept}

    def may_ask(self, host: str, now: datetime) -> bool:
        """False while a registry wants to be left alone."""
        wait = self._read("waits").get(host)
        return not wait or now >= datetime.fromisoformat(wait["until"])

    def wait_longer(self, host: str, now: datetime, wanted: timedelta | None) -> None:
        waits = self._read("waits")
        before = timedelta(seconds=waits[host]["seconds"]) if host in waits else None
        wait = longer_wait(before, wanted)
        until = (now + wait).isoformat()
        waits[host] = {"until": until, "seconds": wait.total_seconds()}
        self._write("waits", waits)

    def answered(self, host: str) -> None:
        waits = self._read("waits")
        if waits.pop(host, None):
            self._write("waits", waits)

    def _all(self) -> dict[str, Any]:
        return json.loads(self._file.read_text()) if self._file.exists() else {}

    def _read(self, kind: str) -> dict[str, Any]:
        return self._all().get(kind, {})

    def _write(self, kind: str, values: dict[str, Any]) -> None:
        write_in_one_step(
            self._file, json.dumps({**self._all(), kind: values}, indent=2)
        )
