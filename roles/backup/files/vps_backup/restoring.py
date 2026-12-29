"""Brings one app back from the storage. After a failure it runs as before (B5)."""

from datetime import datetime
from pathlib import Path

from vps_backup.data_folder import DataFolder
from vps_backup.programs import Programs
from vps_backup.settings import FILES, App
from vps_backup.storage import Copy, Restic


class RestoreError(Exception):
    """What was asked for is not possible, or docker failed. Says what it said."""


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
        self._programs = programs
        self._storage = storage
        self._data = data

    def run(self, copies: list[Copy], now: datetime) -> Path:
        """Replace the app's data, and return where the data from before is."""
        try:
            self._compose("stop")
            if self._data.was_cut_off:
                self._data.put_back()
            self._data.set_aside(self._app.data_folders)
            for copy in copies:
                self._load(copy)
            self._compose("up", "--detach", "--wait")
        except BaseException:  # also when someone stops the program
            self._go_back()
            raise
        return self._data.keep_old(now)

    def _go_back(self) -> None:
        # Not checked, so that the first error is the one that is reported.
        self._programs.run([*self._app.compose, "stop"], {})
        if self._data.was_cut_off:
            self._data.put_back()
        self._programs.run([*self._app.compose, "up", "--detach", "--wait"], {})

    def _load(self, copy: Copy) -> None:
        if copy.part == FILES:
            self._storage.restore_folder(copy, self._app.files_folder)
            return
        database = self._app.database(copy.part)
        if database.load_while == "stopped":
            alone = ["run", "--rm", "--no-deps", "--no-TTY", "--interactive"]
            load = [*self._app.compose, *alone, copy.part, *database.load]
        else:
            self._compose("up", "--detach", "--wait", copy.part)
            load = self._app.in_container(copy.part, database.load, "--interactive")
        self._storage.load_output(copy, load)

    def _compose(self, *words: str) -> None:
        answer = self._programs.run([*self._app.compose, *words], {})
        if answer.returncode != 0:
            said = " / ".join(answer.stderr.strip().splitlines()[-3:])
            raise RestoreError(f"docker compose {words[0]} failed: {said}")
