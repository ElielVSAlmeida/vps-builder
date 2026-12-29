"""Brings the files of the days to the storage of the backups, and back (M9, M10)."""

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from vps_backup.errors import BackupError
from vps_backup.storage import ARCHIVE, Restic

from vps_archive.spool import FOLDER, Spool

# Changed after each upload that worked, for the alert about late ones.
UPLOADED = Path("/var/lib/vps-archive/uploaded")


class ArchiveMissing(BackupError):
    """The storage has nothing of that day."""


@dataclass(frozen=True)
class Upload:
    """One archive. It has the files of all days that were on the server then."""

    id: str
    time: datetime
    server: str

    @classmethod
    def parse(cls, snapshot: dict[str, Any]) -> "Upload":
        tags = dict(tag.split("=", 1) for tag in snapshot["tags"] if "=" in tag)
        time = datetime.fromisoformat(snapshot["time"]).astimezone()
        return cls(snapshot["id"], time, tags.get("server", ""))


class Keeping:
    """Example: Keeping(storage, "4c4c4544", FOLDER).upload(Spool(), now, collected)

    The server is the number that systemd gave it. A new server that replaces a lost one
    has another, so that both keep their part of that day.
    """

    def __init__(self, storage: Restic, server: str, folder: Path = FOLDER) -> None:
        self._storage = storage
        self._tag = f"{ARCHIVE},server={server}"
        self._folder = folder

    def upload(self, spool: Spool, now: datetime, collected: datetime) -> None:
        """Save all days that are here, and remove those that will not be needed again.

        Cleaning up keeps the last archive of each day. That of today is not made yet, so
        only one from an earlier day proves that a file is safe. A day of which something
        is not collected yet stays too: see _most_complete.
        """
        self._storage.ask(["backup", "--tag", self._tag, str(self._folder)])
        today = now.astimezone().date()
        final = [up.time for up in self.uploads(self._tag) if up.time.date() < today]
        if final:
            spool.tidy(max(final), collected)

    def uploads(self, tag: str = ARCHIVE) -> list[Upload]:
        """Of every server that ever used this storage, or of those with this tag."""
        shown = self._storage.ask(["snapshots", "--json", "--tag", tag])
        return [Upload.parse(snapshot) for snapshot in json.loads(shown)]

    def read(self, day: date, file: Path) -> None:
        """Write all that is known of one day into a file for gzip."""
        path = self._folder / f"{day}.jsonl"
        uploads = self.uploads()
        chosen = self._most_complete(uploads, path)
        if not chosen:
            days = sorted(str(upload.time.date()) for upload in uploads) or ["never"]
            known = f"archives were made from {days[0]} to {days[-1]}"
            raise ArchiveMissing(f"there is nothing of {day}: {known}")
        for upload in chosen:
            self._storage.dump(upload.id, str(path), self.pack_into(file))

    def _most_complete(self, uploads: list[Upload], path: Path) -> list[Upload]:
        """One for each server, the earliest first. A file only ever grows, because it stays
        on the server until its day was collected to the end."""
        search = ["find", "--json", "--tag", ARCHIVE, str(path)]
        found = json.loads(self._storage.ask(search))
        sizes = {entry["snapshot"]: entry["matches"][0]["size"] for entry in found}
        best: dict[str, Upload] = {}
        for upload in (upload for upload in uploads if upload.id in sizes):
            known = best.get(upload.server)
            if known is None or sizes[upload.id] > sizes[known.id]:
                best[upload.server] = upload
        return sorted(best.values(), key=lambda upload: upload.time)

    @staticmethod
    def pack_into(file: Path) -> list[str]:
        """Files for gzip can be put one behind the other."""
        return ["sh", "-c", 'exec gzip >> "$0"', str(file)]
