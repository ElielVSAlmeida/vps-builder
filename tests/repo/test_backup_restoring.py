"""B5: the right copies are chosen, and a restore that fails leaves the app as it was."""

import json
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_programs import FakePrograms
from vps_backup.data_folder import DataFolder
from vps_backup.errors import BackupError
from vps_backup.programs import RealPrograms
from vps_backup.restoring import Restore, RestoreError, choose, missing
from vps_backup.settings import App
from vps_backup.storage import Copy, Restic

NOON = datetime(2026, 12, 29, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)
BLOG = App.parse(
    {
        "name": "blog",
        "writable": ["/uploads", "/var/cache"],
        "databases": [
            {
                "name": "one",
                "copy": ["copy-one"],
                "load": ["load-one"],
                "load_while": "running",
                "contents": ["count-one"],
            },
            {
                "name": "two",
                "copy": ["copy-two"],
                "load": ["load-two"],
                "load_while": "stopped",
                "contents": ["count-two"],
            },
        ],
    }
)
COPIES = [
    Copy(f"{part}-{age}", "blog", part, NOON - age * HOUR)
    for part in ("one", "two", "files")
    for age in (0, 1, 2)
]


@dataclass
class SizedPrograms(FakePrograms):
    """Also knows how large each copy is. Example: SizedPrograms(size=5)"""

    size: int = 1

    def run(
        self, command: list[str], environment: dict[str, str], text: str = ""
    ) -> subprocess.CompletedProcess[str]:
        answer = super().run(command, environment, text)
        if "stats" not in command or answer.returncode != 0:
            return answer
        shown = json.dumps({"total_size": self.size})
        return subprocess.CompletedProcess(command, 0, shown, "")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """An app that has data from before in every place."""
    for name in ("one", "two", "app/uploads", "app/var/cache"):
        (tmp_path / "data" / name).mkdir(parents=True)
        (tmp_path / "data" / name / "old").write_text("from before")
    (tmp_path / "data/one").chmod(0o700)
    return tmp_path


def restore_with(programs: FakePrograms, folder: Path) -> Path:
    storage = Restic({}, programs)
    restore = Restore(BLOG, programs, storage, DataFolder(folder))
    return restore.run(choose(BLOG, COPIES, None), NOON)


def old_files(folder: Path) -> int:
    return len(list(folder.rglob("old")))


def test_B5_newest_copy_of_each_part_is_chosen() -> None:
    chosen = choose(BLOG, COPIES, None)
    assert [copy.id for copy in chosen] == ["one-0", "two-0", "files-0"]


def test_B5_an_older_time_chooses_the_last_copy_before_it() -> None:
    chosen = choose(BLOG, COPIES, NOON - 1.5 * HOUR)
    assert [copy.id for copy in chosen] == ["one-2", "two-2", "files-2"]


def test_B5_a_time_without_copies_names_the_times_that_exist() -> None:
    with pytest.raises(RestoreError, match=r"blog.*from 2026-12-29.*to 2026-12-29"):
        choose(BLOG, COPIES, NOON - 5 * HOUR)


def test_B5_a_part_without_a_copy_does_not_keep_the_others_back() -> None:
    """Such as a database that was too large to copy, on the day the server is lost."""
    without_files = [copy for copy in COPIES if copy.part != "files"]
    chosen = choose(BLOG, without_files, None)
    assert [copy.id for copy in chosen] == ["one-0", "two-0"]
    assert missing(BLOG, chosen) == ["files"]


def test_B5_an_app_without_any_copy_is_named() -> None:
    with pytest.raises(RestoreError, match="no copy of blog at all"):
        choose(BLOG, [], None)


def test_B5_a_restore_that_does_not_fit_on_the_disk_is_refused(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk stops every app on the server. Databases need room to load a copy."""
    free = 5 * 2**20
    monkeypatch.setattr("vps_backup.restoring.free_space", lambda folder: free)
    restore_with(SizedPrograms(size=2**20), folder)

    programs = SizedPrograms(size=2**20 + 1)
    with pytest.raises(RestoreError, match="blog: not enough free disk space.*5 MB"):
        restore_with(programs, folder)
    assert not any("load-one" in command for command in programs.commands)
    assert [e.name for e in folder.iterdir() if "before" not in e.name] == ["data"]


def test_B5_data_from_before_stays_next_to_the_restored_data(folder: Path) -> None:
    kept = restore_with(SizedPrograms(), folder)
    assert kept.name.startswith("data-before-2026-12-29")
    assert old_files(kept) == 4
    assert old_files(folder / "data") == 0


def test_B5_loading_starts_with_empty_folders_like_the_old_ones(folder: Path) -> None:
    """Docker does not create missing folders, and a database needs to own its folder."""
    restore_with(SizedPrograms(), folder)
    assert (folder / "data/app/var/cache").is_dir()
    assert (folder / "data/one").stat().st_mode & 0o777 == 0o700


def test_B5_everything_is_loaded_between_stopping_and_starting(folder: Path) -> None:
    programs = SizedPrograms()
    restore_with(programs, folder)
    said = [" ".join(command) for command in programs.commands]
    steps = ["compose stop", "load-one", "load-two", "restore files-0", "up"]
    assert "stop" in said[0]
    assert "up --detach --wait" in said[-1] and not said[-1].endswith("one")
    for step in steps[1:4]:
        assert any(step in line for line in said[1:-1]), step


def test_B5_a_database_that_loads_while_stopped_is_not_started(folder: Path) -> None:
    programs = SizedPrograms()
    restore_with(programs, folder)
    said = [" ".join(command) for command in programs.commands]
    assert any(line.endswith("up --detach --wait one") for line in said)
    assert not any(line.endswith("up --detach --wait two") for line in said)
    assert any(" run --rm --no-deps " in line and "load-two" in line for line in said)


@pytest.mark.parametrize("failing", range(11))
def test_B5_after_a_failure_the_old_data_is_back(folder: Path, failing: int) -> None:
    """Whatever step fails: stopping, sending or loading a copy, or starting the app."""
    good = [(0, "", "")] * failing
    programs = SizedPrograms([*good, (1, "", "it broke")])
    with pytest.raises(BackupError, match="it broke"):
        restore_with(programs, folder)
    assert old_files(folder / "data") == 4
    assert [entry.name for entry in folder.iterdir()] == ["data"]
    assert "up --detach --wait" in " ".join(programs.commands[-1])


def test_B5_a_restore_that_was_cut_off_starts_from_the_old_data(folder: Path) -> None:
    data = DataFolder(folder)
    data.set_aside(BLOG.data_folders)
    (folder / "data/one/half").write_text("half of a copy")
    assert data.was_cut_off
    kept = restore_with(SizedPrograms(), folder)
    assert old_files(kept) == 4
    assert not list(folder.rglob("half"))
    assert not data.was_cut_off


def test_B5_a_copy_that_ends_too_early_is_noticed() -> None:
    """psql takes the end of a cut-off copy for the end of the data, and is content."""
    first, second = RealPrograms().pipe(
        ["sh", "-c", "echo half; echo gone >&2; exit 1"], ["cat"], {}
    )
    assert (first.returncode, first.stderr, second.returncode) == (1, "gone\n", 0)
    assert second.stdout == "half\n"


def test_B5_an_error_message_may_contain_anything() -> None:
    """A loader that complains about a binary copy can quote parts of it."""
    complain = ["sh", "-c", r"cat >/dev/null; printf 'bad: \377\376' >&2; exit 1"]
    _, loaded = RealPrograms().pipe(["echo"], complain, {})
    assert loaded.stderr.startswith("bad: ")
    assert RealPrograms().run(complain, {}).stderr.startswith("bad: ")


def test_B5_sending_stops_when_nobody_reads() -> None:
    first, second = RealPrograms().pipe(["yes"], ["sh", "-c", "exit 3"], {})
    assert second.returncode == 3
    assert first.returncode != 0


def test_B5_the_key_is_given_to_restic_only() -> None:
    show = ["sh", "-c", "echo ${KEY:-none}"]
    both = ["sh", "-c", "cat; echo ${KEY:-none}"]
    _, second = RealPrograms().pipe(show, both, {"KEY": "test"})
    assert second.stdout == "test\nnone\n"
    assert isinstance(second, subprocess.CompletedProcess)
