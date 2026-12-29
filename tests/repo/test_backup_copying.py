"""B1: every part of every app is copied, and one that fails does not stop the others."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from vps_backup.copying import copy_app, parts_from_before
from vps_backup.settings import App, Settings
from vps_backup.state import State
from vps_backup.storage import Copy, StorageError

BLOG = {
    "name": "blog",
    "writable": ["/uploads"],
    "databases": [
        {
            "name": name,
            "copy": ["dump", name],
            "load": ["load", name],
            "load_while": "running",
            "contents": ["count", name],
        }
        for name in ("one", "two")
    ],
}


class FakeStorage:
    """Remembers what it was given. Example: FakeStorage(broken={"one"})"""

    def __init__(self, broken: frozenset[str] = frozenset()) -> None:
        self.broken = broken
        self.saved: dict[str, list[str] | Path] = {}

    def save_output(self, app: str, part: str, command: list[str]) -> None:
        self._save(app, part, command)

    def save_folder(self, app: str, part: str, folder: Path) -> None:
        self._save(app, part, folder)

    def _save(self, app: str, part: str, source: list[str] | Path) -> None:
        if part in self.broken:
            raise StorageError(f"no copy of {part}")
        self.saved[f"{app}/{part}"] = source


def test_B1_every_database_and_the_files_are_copied() -> None:
    storage = FakeStorage()
    assert copy_app(App.parse(BLOG), storage) == []
    assert storage.saved == {
        "blog/one": ["docker", "exec", "app-blog-one-1", "dump", "one"],
        "blog/two": ["docker", "exec", "app-blog-two-1", "dump", "two"],
        "blog/files": Path("/srv/apps/blog/data/app"),
    }


@pytest.mark.parametrize("broken", ["one", "two", "files"])
def test_B1_part_that_fails_is_named_and_does_not_stop_the_others(broken: str) -> None:
    storage = FakeStorage(frozenset({broken}))
    failures = copy_app(App.parse(BLOG), storage)
    assert [(f.app, f.part, f.reason) for f in failures] == [
        ("blog", broken, f"no copy of {broken}")
    ]
    assert set(storage.saved) == {"blog/one", "blog/two", "blog/files"} - {
        f"blog/{broken}"
    }


def test_B1_app_with_nothing_to_copy_is_not_a_failure() -> None:
    app = App.parse({"name": "shop", "writable": [], "databases": []})
    storage = FakeStorage()
    assert copy_app(app, storage) == []
    assert storage.saved == {}


def test_B6_backups_of_a_lost_server_wait_until_someone_restores_them(
    tmp_path: Path,
) -> None:
    """The new server starts empty. Its copies would be the newest, and restored instead."""
    now = datetime.now(UTC)
    state = State(tmp_path / "state.json")
    lost = [Copy("abc", "blog", "one", now), Copy("def", "shop", "files", now)]
    blog = App.parse(BLOG)
    assert parts_from_before(blog, lost, state) == ["one"]

    state.remember_copy("blog", "one", now)
    assert parts_from_before(blog, lost, state) == []


def test_settings_name_the_app_that_is_not_there() -> None:
    settings = Settings.parse({"apps": [BLOG], "environment": {}})
    assert settings.app("blog").name == "blog"
    with pytest.raises(KeyError, match="'shop'.*blog"):
        settings.app("shop")
