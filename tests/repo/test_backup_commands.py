"""What the commands of vps-backup report and remember, and when they wait."""

import argparse
import fcntl
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_programs import FakePrograms
from vps_backup import commands, locks
from vps_backup.__main__ import COMMANDS, parse
from vps_backup.containers import Containers, DockerError
from vps_backup.settings import App, Database, Settings
from vps_backup.state import State
from vps_backup.storage import Copy, StorageError

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)
EVERYTHING = argparse.Namespace(app=None, at=None)


class FakeStorage:
    """Has one copy of the files of each app. Example: FakeStorage(["blog"], ["blog"])"""

    def __init__(self, apps: list[str], damaged: list[str]) -> None:
        self._apps = apps
        self._damaged = damaged
        self.saved: list[str] = []

    def copies(self) -> list[Copy]:
        return [Copy(f"{app}-0", app, "files", NOW) for app in self._apps]

    def unlock(self) -> None:
        """Nothing is ever locked here."""

    def save_folder(self, app: str, part: str, folder: Path) -> None:
        self.saved.append(f"{app}/{part}")

    def read_folder(self, copy: Copy, folder: Path) -> None:
        if copy.app in self._damaged:
            raise StorageError(f"{copy.app}/{copy.part}: damaged")


class Bench:
    """A server with two apps that only have files. Counts the uses of the lock."""

    def __init__(self, folder: Path, storage: FakeStorage) -> None:
        names = ("blog", "shop")
        apps = [
            App.parse({"name": name, "writable": ["/data"], "databases": []})
            for name in names
        ]
        self.state = State(folder / "state.json")
        self.locked = 0
        self.server = commands.Server(
            Settings(apps, {}), storage, self.state, FakePrograms(), self._lock  # type: ignore[arg-type]
        )

    @contextmanager
    def _lock(self) -> Iterator[None]:
        self.locked += 1
        yield


def reported(capsys: pytest.CaptureFixture[str]) -> list[dict[str, str]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_B5_one_bad_app_does_not_stop_the_rehearsal_of_the_next(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = Bench(tmp_path, FakeStorage(["blog", "shop"], damaged=["blog"]))
    assert commands.run_rehearse(bench.server, EVERYTHING) == 1
    assert [(line["app"], line["problem"]) for line in reported(capsys)] == [
        ("blog", "blog/files: damaged"),
        ("shop", "none"),
    ]
    blog, shop = bench.state.rehearsal("blog"), bench.state.rehearsal("shop")
    assert blog and blog[1] == "blog/files: damaged"
    assert shop and shop[1] is None
    assert bench.locked == 2, "only while it writes each result"


def test_B5_an_app_without_any_copy_fails_the_rehearsal(tmp_path: Path) -> None:
    bench = Bench(tmp_path, FakeStorage(["blog"], damaged=[]))
    assert commands.run_rehearse(bench.server, EVERYTHING) == 1
    shop = bench.state.rehearsal("shop")
    assert shop and shop[1] and "shop" in shop[1]


def test_B6_app_with_older_copies_waits_and_the_others_are_copied(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    storage = FakeStorage(["blog"], damaged=[])
    bench = Bench(tmp_path, storage)
    assert commands.run_copy(bench.server, EVERYTHING) == commands.WAITING
    assert storage.saved == ["shop/files"]
    events = {line["app"]: line["event"] for line in reported(capsys)}
    assert events == {"blog": "waiting", "shop": "copied"}

    commands.run_start_fresh(bench.server, argparse.Namespace(app="blog"))
    assert commands.run_copy(bench.server, EVERYTHING) == 0


def test_B1_the_lock_keeps_a_second_run_out(tmp_path: Path) -> None:
    file = tmp_path / "lock"
    with locks.only_one_at_a_time(file), file.open("w") as second:
        with pytest.raises(BlockingIOError):
            fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with file.open("w") as later:
        fcntl.flock(later, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_B1_only_commands_that_change_nothing_run_without_a_lock() -> None:
    without = {name for name, command in COMMANDS.items() if command.lock is None}
    assert without == {"choose", "list", "rehearsals", "try-delete"}
    assert COMMANDS["rehearse"].lock != COMMANDS["copy"].lock, "copies would wait"


def test_B5_a_time_without_a_zone_is_the_servers_time() -> None:
    chosen = parse(["restore", "blog", "--at", "2026-12-29 14:00"])
    assert chosen.at.utcoffset() is not None
    assert (chosen.app, chosen.at.hour) == ("blog", 14)


def test_B5_a_count_that_is_no_number_is_named() -> None:
    database = Database("one", ["dump"], ["load"], "running", ["count"])
    containers = Containers(["docker", "compose"], FakePrograms([(0, "oops\n", "")]))
    with pytest.raises(DockerError, match="one.*'oops'.*a number"):
        containers.contents(database)
