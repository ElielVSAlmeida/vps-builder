"""B5: every month, the newest copies are loaded somewhere else and compared."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_programs import FakePrograms
from vps_backup.rehearsal import Rehearsal, RehearsalError
from vps_backup.settings import App
from vps_backup.state import State
from vps_backup.storage import Copy, Restic, StorageError

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)
BLOG = App.parse(
    {
        "name": "blog",
        "writable": ["/uploads"],
        "databases": [
            {
                "name": "one",
                "copy": ["copy-one"],
                "load": ["load-one"],
                "load_while": "running",
                "contents": ["count-one"],
            }
        ],
    }
)
DATABASE = Copy("one-0", "blog", "one", NOW)
FILES = Copy("files-0", "blog", "files", NOW)
OK = (0, "", "")
MOUNTS = json.dumps(
    {
        "services": {
            "one": {
                "volumes": [
                    {"source": "/srv/apps/blog/data/one", "target": "/var/lib/one"},
                    {"source": "/srv/apps/blog/adaptors/one/x", "target": "/etc/one"},
                ]
            }
        }
    }
)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "live/data/one").mkdir(parents=True)
    (tmp_path / "live/data/one/table").write_text("some rows")
    return tmp_path


def rehearse(programs: FakePrograms, folder: Path, copy: Copy) -> None:
    storage = Restic({}, programs)
    live, own = folder / "live", folder / "rehearsal"
    Rehearsal(BLOG, programs, storage, live, own).run(copy)


def answers(live: str, loaded: str) -> list[tuple[int, str, str]]:
    """In order: old leftovers, live count, mounts, start, dump, load, start, count."""
    return [OK, (0, live, ""), (0, MOUNTS, ""), OK, OK, OK, OK, (0, loaded, "")]


def test_B5_a_copy_with_contents_passes(folder: Path) -> None:
    programs = FakePrograms(answers("12\n", "11\n"))
    rehearse(programs, folder, DATABASE)
    assert not (folder / "rehearsal").exists(), "it cleans up"
    assert "down" in programs.commands[-1]


def test_B5_an_empty_database_may_have_an_empty_copy(folder: Path) -> None:
    rehearse(FakePrograms(answers("0\n", "0\n")), folder, DATABASE)


def test_B5_an_empty_copy_of_a_database_with_contents_fails(folder: Path) -> None:
    programs = FakePrograms(answers("12\n", "0\n"))
    with pytest.raises(RehearsalError, match="blog/one.*is empty.*12"):
        rehearse(programs, folder, DATABASE)
    assert not (folder / "rehearsal").exists()
    assert "down" in programs.commands[-1]


def test_B5_it_never_touches_the_live_containers_or_a_network(folder: Path) -> None:
    programs = FakePrograms(answers("12\n", "12\n"))
    written: list[str] = []
    original = programs.run

    def remember(command: list[str], *rest: object) -> object:
        override = folder / "rehearsal/override.yml"
        if override.exists():
            written.append(override.read_text())
        return original(command, *rest)  # type: ignore[arg-type]

    programs.run = remember  # type: ignore[method-assign, assignment]
    rehearse(programs, folder, DATABASE)
    changing = [c for c in programs.commands if {"up", "run", "down"} & set(c)]
    assert changing and all("rehearsal-blog" in command for command in changing)
    assert "network_mode: none" in written[0]
    assert f"source: {folder}/rehearsal/one" in written[0]
    assert "target: /var/lib/one" in written[0]


def test_B5_a_full_disk_is_worse_than_no_rehearsal(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All apps stop working when the disk is full."""
    monkeypatch.setattr("vps_backup.rehearsal.free_space", lambda folder: 10)
    programs = FakePrograms(answers("12\n", "12\n"))
    with pytest.raises(RehearsalError, match="not enough free disk space"):
        rehearse(programs, folder, DATABASE)
    assert not any("load-one" in command for command in programs.commands)


def test_B5_files_are_read_back_without_writing_them(folder: Path) -> None:
    programs = FakePrograms([OK, OK])
    rehearse(programs, folder, FILES)
    dump, listing = programs.commands
    assert "dump" in dump and "--archive" in dump
    assert listing[0] == "tar"


def test_B5_files_that_cannot_be_read_back_fail(folder: Path) -> None:
    programs = FakePrograms([(1, "", "pack file is damaged"), OK])
    with pytest.raises(StorageError, match="damaged"):
        rehearse(programs, folder, FILES)


def test_B5_the_result_is_remembered_until_the_next_one(tmp_path: Path) -> None:
    file = tmp_path / "state.json"
    State(file).remember_rehearsal("blog", NOW, "blog/one: the copy is empty")
    assert State(file).rehearsal("blog") == (NOW, "blog/one: the copy is empty")
    State(file).remember_rehearsal("blog", NOW, None)
    assert State(file).rehearsal("blog") == (NOW, None)
    assert State(file).rehearsal("shop") is None
