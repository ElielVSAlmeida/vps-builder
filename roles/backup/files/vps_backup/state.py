"""What this server remembers about its backups, so that missing ones are noticed."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

FILE = Path("/var/lib/vps-backup/state.json")


class State:
    """Reads the file every time, because another vps-backup may have changed it.

    Example: State(FILE).storage("s3:https://storage.example.com/web1")
    """

    def __init__(self, file: Path) -> None:
        self._file = file

    def storage(self, address: str) -> str | None:
        """The number of the storage that this server used at an address."""
        return self._known("storages").get(address)

    def remember_storage(self, address: str, identity: str) -> None:
        self._remember("storages", address, identity)

    def first_copy(self, app: str, part: str) -> datetime | None:
        """Since when this server is the one that copies a part (B4, B6)."""
        return self._time("first_copies", app, part)

    def last_copy(self, app: str, part: str) -> datetime | None:
        """The last one that is complete. The storage also has some that are not (B1)."""
        return self._time("last_copies", app, part)

    def remember_start(self, app: str, part: str, time: datetime) -> None:
        """From now on, this server may copy the part."""
        if not self.first_copy(app, part):
            self._remember("first_copies", f"{app}/{part}", time.isoformat())

    def remember_copy(self, app: str, part: str, time: datetime) -> None:
        self.remember_start(app, part, time)
        self._remember("last_copies", f"{app}/{part}", time.isoformat())

    def rehearsal(self, app: str) -> tuple[datetime, str | None] | None:
        """When the copies of an app were last tried, and what was wrong (B5)."""
        found = self._known("rehearsals").get(app)
        if not found:
            return None
        return datetime.fromisoformat(found["time"]), found["problem"]

    def remember_rehearsal(self, app: str, time: datetime, problem: str | None) -> None:
        result = {"time": time.isoformat(), "problem": problem}
        self._remember("rehearsals", app, result)

    def _time(self, kind: str, app: str, part: str) -> datetime | None:
        found = self._known(kind).get(f"{app}/{part}")
        return datetime.fromisoformat(found) if found else None

    def _read(self) -> dict[str, dict[str, Any]]:
        return json.loads(self._file.read_text()) if self._file.exists() else {}

    def _known(self, kind: str) -> dict[str, Any]:
        return self._read().get(kind, {})

    def _remember(self, kind: str, name: str, value: Any) -> None:
        """Write a new file first, so that a restart cannot leave half of one."""
        known = self._read()
        known.setdefault(kind, {})[name] = value
        new = self._file.with_suffix(".new")
        new.write_text(json.dumps(known, indent=2))
        new.replace(self._file)
