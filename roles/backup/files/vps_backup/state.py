"""What this server remembers about its backups, so that missing ones are noticed."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

FILE = Path("/var/lib/vps-backup/state.json")


class State:
    """Example: State(FILE).storage("s3:https://storage.example.com/web1")"""

    def __init__(self, file: Path) -> None:
        self._file = file
        known: dict[str, Any] = json.loads(file.read_text()) if file.exists() else {}
        self._storages: dict[str, str] = known.get("storages", {})
        self._first_copies: dict[str, str] = known.get("first_copies", {})

    def storage(self, address: str) -> str | None:
        """The number of the storage that this server used at an address."""
        return self._storages.get(address)

    def remember_storage(self, address: str, identity: str) -> None:
        self._storages[address] = identity
        self._save()

    def first_copy(self, app: str, part: str) -> datetime | None:
        """When this server copied a part for the first time (B4)."""
        found = self._first_copies.get(f"{app}/{part}")
        return datetime.fromisoformat(found) if found else None

    def remember_copy(self, app: str, part: str, time: datetime) -> None:
        if f"{app}/{part}" in self._first_copies:
            return
        self._first_copies[f"{app}/{part}"] = time.isoformat()
        self._save()

    def _save(self) -> None:
        """Write a new file first, so that a restart cannot leave half of one."""
        known = {"storages": self._storages, "first_copies": self._first_copies}
        new = self._file.with_suffix(".new")
        new.write_text(json.dumps(known, indent=2))
        new.replace(self._file)
