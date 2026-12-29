"""Brings one app back from the storage. After a failure it runs as before (B5)."""

from datetime import datetime
from pathlib import Path

from vps_backup.containers import Containers
from vps_backup.data_folder import DataFolder
from vps_backup.disk import compared, free_space
from vps_backup.errors import BackupError
from vps_backup.programs import Programs
from vps_backup.settings import FILES, App
from vps_backup.storage import Copy, Restic


class RestoreError(BackupError):
    """There is no copy like the one that was asked for, or no room for it."""


def shown(time: datetime) -> str:
    """In the server's time zone, which is also how --at is read."""
    return f"{time.astimezone():%Y-%m-%d %H:%M}"


def choose(app: App, copies: list[Copy], at: datetime | None) -> list[Copy]:
    """The newest copy of each part, or the newest that is not younger than a time.

    A part without one is left out, because it must not keep the others from coming back.
    Example: choose(app, storage.copies(), None)
    """
    own = sorted(
        (copy for copy in copies if copy.app == app.name and copy.part in app.parts),
        key=lambda copy: copy.time,
    )
    if not own:
        raise RestoreError(f"there is no copy of {app.name} at all")
    newest = {copy.part: copy for copy in own if at is None or copy.time <= at}
    if not newest:
        existing = f"from {shown(own[0].time)} to {shown(own[-1].time)}"
        raise RestoreError(f"there is no copy of {app.name} that old, only {existing}")
    return [newest[part] for part in app.parts if part in newest]


def missing(app: App, chosen: list[Copy]) -> list[str]:
    """The parts that have no copy. Example: missing(app, choose(app, copies, None))"""
    found = {copy.part for copy in chosen}
    return [part for part in app.parts if part not in found]


class Restore:
    """Example: Restore(app, RealPrograms(), storage, DataFolder(app.folder)).run(copies, now)"""

    def __init__(
        self, app: App, programs: Programs, storage: Restic, data: DataFolder
    ) -> None:
        self._app = app
        self._containers = Containers(app.compose, programs)
        self._storage = storage
        self._data = data

    def run(self, copies: list[Copy], now: datetime) -> Path:
        """Replace the app's data, and return where the data from before is."""
        try:
            self._containers.do("stop")
            if self._data.was_cut_off:
                self._data.put_back()
            self._check_space(copies)
            self._data.set_aside(self._app.data_folders)
            for copy in copies:
                self._load(copy)
            self._containers.start()
        except BaseException:  # also when someone stops the program
            self._go_back()
            raise
        return self._data.keep_old(now)

    def _check_space(self, copies: list[Copy]) -> None:
        """The old data stays, and a database needs about twice the size of its copy."""
        sizes = {copy.part: self._storage.size(copy) for copy in copies}
        needed = 2 * sum(sizes.values()) - sizes.get(FILES, 0)
        free = free_space(self._data.place)
        if free < needed:
            raise RestoreError(
                f"{self._app.name}: not enough free disk space to restore it: "
                f"{compared(free, needed)}"
            )

    def _go_back(self) -> None:
        self._containers.try_to("stop")
        if self._data.was_cut_off:
            self._data.put_back()
        self._containers.try_to("up", "--detach", "--wait")

    def _load(self, copy: Copy) -> None:
        if copy.part == FILES:
            self._storage.restore_folder(copy, self._app.files_folder)
            return
        load = self._containers.loader(self._app.database(copy.part))
        self._storage.load_output(copy, load)
