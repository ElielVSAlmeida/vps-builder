"""Copies apps to the storage. A part that fails does not stop the others (B1)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from vps_backup.settings import FILES, App
from vps_backup.storage import StorageError


class Storage(Protocol):
    def save_output(self, app: str, part: str, command: list[str]) -> None: ...

    def save_folder(self, app: str, part: str, folder: Path) -> None: ...


@dataclass(frozen=True)
class Failure:
    app: str
    part: str
    reason: str


def copy_part(app: App, part: str, storage: Storage) -> None:
    if part == FILES:
        storage.save_folder(app.name, part, app.files_folder)
        return
    command = app.in_container(part, app.database(part).copy)
    storage.save_output(app.name, part, command)


def copy_app(app: App, storage: Storage) -> list[Failure]:
    """Copy everything of one app. Example: copy_app(settings.app("blog"), storage) == []"""
    failures = []
    for part in app.parts:
        try:
            copy_part(app, part, storage)
        except StorageError as error:
            failures.append(Failure(app.name, part, str(error)))
    return failures
