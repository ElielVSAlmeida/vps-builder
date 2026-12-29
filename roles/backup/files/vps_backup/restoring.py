"""Brings one app back from the storage. After a failure it runs as before (B5)."""

from datetime import datetime
from pathlib import Path

from vps_backup.containers import Containers
from vps_backup.data_folder import DataFolder
from vps_backup.errors import BackupError
from vps_backup.programs import Programs
from vps_backup.settings import FILES, App
from vps_backup.storage import Copy, Restic


class RestoreError(BackupError):
    """There is no copy like the one that was asked for."""


def shown(time: datetime) -> str:
    """In the server's time zone, which is also how --at is read."""
    return f"{time.astimezone():%Y-%m-%d %H:%M}"


def choose(app: App, copies: list[Copy], at: datetime | None) -> list[Copy]:
    """The newest copy of each part, or the newest that is not younger than a time.

    Example: choose(app, storage.copies(), None)
    """
    chosen = []
    for part in app.parts:
        name = f"{app.name}/{part}"
        own = [copy for copy in copies if (copy.app, copy.part) == (app.name, part)]
        own.sort(key=lambda copy: copy.time)
        if not own:
            raise RestoreError(f"there is no copy of {name} at all")
        fitting = [copy for copy in own if at is None or copy.time <= at]
        if not fitting:
            existing = f"from {shown(own[0].time)} to {shown(own[-1].time)}"
            raise RestoreError(f"there is no copy of {name} that old, only {existing}")
        chosen.append(fitting[-1])
    return chosen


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
            self._data.set_aside(self._app.data_folders)
            for copy in copies:
                self._load(copy)
            self._containers.start()
        except BaseException:  # also when someone stops the program
            self._go_back()
            raise
        return self._data.keep_old(now)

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
