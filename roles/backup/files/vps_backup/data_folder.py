"""Where the data of one app is, and where it waits while a restore replaces it."""

import os
import shutil
from datetime import datetime
from pathlib import Path


def create_like(new: Path, old: Path) -> None:
    """Create an empty folder with the owner and rights of another one."""
    example = old.stat()
    new.mkdir()
    os.chown(new, example.st_uid, example.st_gid)
    new.chmod(example.st_mode & 0o7777)


class DataFolder:
    """Example: DataFolder(Path("/srv/apps/blog")).was_cut_off"""

    def __init__(self, app_folder: Path) -> None:
        self.place = app_folder
        self._current = app_folder / "data"
        # The name says how far a restore got, also after a restart in the middle of one.
        self._replaced = app_folder / "data-being-replaced"

    @property
    def was_cut_off(self) -> bool:
        """Whether a restore stopped halfway, so that the current data is incomplete."""
        return self._replaced.exists()

    def set_aside(self, folders: list[str]) -> None:
        """Start with empty folders that have the owners and rights of the old ones."""
        self._current.rename(self._replaced)
        for folder in folders:
            self._create_like_before(Path(folder))

    def put_back(self) -> None:
        """Undo set_aside(). What was loaded until now came from a copy that still exists."""
        if self._current.exists():
            shutil.rmtree(self._current)
        self._replaced.rename(self._current)

    def keep_old(self, time: datetime) -> Path:
        """The restore is complete. The old data stays until someone deletes it."""
        kept = self._current.with_name(f"data-before-{time:%Y-%m-%d-%H%M%S}")
        return self._replaced.rename(kept)

    def _create_like_before(self, folder: Path) -> None:
        for path in [*reversed(folder.parents), folder]:
            if not (self._current / path).exists():
                create_like(self._current / path, self._replaced / path)
