"""Loads a copy into a throwaway database, to prove that it can be restored (B5)."""

import json
import shutil
from pathlib import Path

from vps_backup.containers import Containers
from vps_backup.data_folder import create_like
from vps_backup.disk import compared, free_space, used_space
from vps_backup.errors import BackupError
from vps_backup.programs import Programs
from vps_backup.settings import FILES, App
from vps_backup.storage import Copy, Restic

# Without a network, a loaded job queue cannot send anything a second time. If the server
# runs out of memory, Linux ends the program with the highest score first: this one.
OVERRIDE = """services:
  {name}:
    network_mode: none
    networks: !reset null
    restart: "no"
    oom_score_adj: 1000
    volumes:
      - {{type: bind, source: {source}, target: {target}}}
"""


class RehearsalError(BackupError):
    """The copy cannot be trusted, or there was no room to try it."""


class Rehearsal:
    """Example: Rehearsal(app, RealPrograms(), storage, app.folder, FOLDER).run(copy)"""

    def __init__(
        self, app: App, programs: Programs, storage: Restic, live: Path, folder: Path
    ) -> None:
        self._app = app
        self._storage = storage
        self._live_folder = live
        self._folder = folder
        project = ["--project-name", f"rehearsal-{app.name}"]
        override = ["--file", str(folder / "override.yml")]
        self._live = Containers(app.compose, programs)
        self._own = Containers([*app.compose, *override, *project], programs)
        # Finds its containers by the name alone, also when the files are gone.
        self._leftovers = Containers(["docker", "compose", *project], programs)

    def run(self, copy: Copy) -> None:
        """Raises an error that names the copy, unless it can be restored."""
        if copy.part == FILES:
            self._storage.read_folder(copy, self._app.files_folder)
            return
        self._clean()
        try:
            expected, found = self._try_database(copy)
        finally:
            self._clean()
        if expected > 0 and found == 0:
            raise RehearsalError(
                f"{copy.app}/{copy.part}: the restored copy is empty, but the live "
                f"database has contents ({expected})"
            )

    def _try_database(self, copy: Copy) -> tuple[int, int]:
        """How much is in the live database, and how much in the restored copy."""
        database = self._app.database(copy.part)
        expected = self._live.contents(database)
        self._check_space(copy)
        self._prepare(copy.part)
        self._storage.load_output(copy, self._own.loader(database))
        self._own.start(database.name)
        return expected, self._own.contents(database)

    def _check_space(self, copy: Copy) -> None:
        needed = 2 * used_space(self._live_folder / "data" / copy.part)
        free = free_space(self._live_folder)
        if free < needed:
            raise RehearsalError(
                f"{copy.app}/{copy.part}: not enough free disk space to try the copy: "
                f"{compared(free, needed)}"
            )

    def _prepare(self, name: str) -> None:
        """An empty folder instead of the live data, and no network."""
        shown = json.loads(self._live.do("config", "--format", "json"))
        mounts = shown["services"][name]["volumes"]
        data = next(m for m in mounts if m["source"].endswith(f"/data/{name}"))
        self._folder.mkdir()
        create_like(self._folder / name, self._live_folder / "data" / name)
        text = OVERRIDE.format(
            name=name, source=self._folder / name, target=data["target"]
        )
        (self._folder / "override.yml").write_text(text)

    def _clean(self) -> None:
        # Nothing here is worth a clean end, and systemd does not wait long for one.
        self._leftovers.try_to("down", "--volumes", "--remove-orphans", "--timeout=1")
        if self._folder.exists():
            shutil.rmtree(self._folder)
