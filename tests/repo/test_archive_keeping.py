"""M9, M10: days go to the storage, stay 13 months, and can be read back."""

import gzip
import json
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import vps_archive.__main__ as archive_command
from fake_programs import FakePrograms
from vps_archive.keeping import ArchiveMissing, Keeping
from vps_archive.spool import Spool
from vps_backup import locks
from vps_backup.programs import RealPrograms
from vps_backup.storage import Restic

NOW = datetime(2026, 12, 29, 12, 10, tzinfo=UTC)


def snapshot(identity: str, time: str, server: str = "new") -> dict[str, Any]:
    return {"id": identity, "time": time, "tags": ["archive", f"server={server}"]}


def match(identity: str, size: int) -> dict[str, Any]:
    return {"snapshot": identity, "hits": 1, "matches": [{"path": "x", "size": size}]}


def answer(value: Any) -> tuple[int, str, str]:
    return (0, json.dumps(value), "")


def spool_with(folder: Path, *days: tuple[str, datetime]) -> Spool:
    for day, changed in days:
        file = folder / f"{day}.jsonl"
        file.write_text("{}\n")
        os.utime(file, (changed.timestamp(), changed.timestamp()))
    return Spool(folder)


def kept(folder: Path) -> list[str]:
    return sorted(file.stem for file in folder.glob("*.jsonl"))


def test_M9_a_day_leaves_the_server_only_when_a_later_day_has_all_of_it(
    tmp_path: Path,
) -> None:
    """Of every day, only its last archive is kept, so only that one counts."""
    spool = spool_with(
        tmp_path,
        ("2026-12-27", datetime(2026, 12, 28, 0, 5, tzinfo=UTC)),
        ("2026-12-28", datetime(2026, 12, 29, 0, 5, tzinfo=UTC)),
        ("2026-12-29", NOW),
    )
    programs = FakePrograms(
        [
            (0, "", ""),
            answer(
                [
                    snapshot("a", "2026-12-28T11:10:00Z"),
                    snapshot("b", "2026-12-28T23:10:00Z"),
                    snapshot("c", "2026-12-29T12:10:00Z"),
                ]
            ),
        ]
    )
    Keeping(Restic({}, programs), "new", tmp_path).upload(spool, NOW, collected=NOW)
    assert kept(tmp_path) == ["2026-12-28", "2026-12-29"]
    saved, listed = programs.commands
    assert saved[-3:] == ["--tag", "archive,server=new", str(tmp_path)]
    assert "archive,server=new" in listed, "not what another server saved"


def test_M9_after_a_long_break_nothing_is_removed_too_early(tmp_path: Path) -> None:
    """The first archive after the break has the old day, but may not be the last one of
    today, which is the one that stays."""
    spool = spool_with(tmp_path, ("2026-12-20", datetime(2026, 12, 20, 9, tzinfo=UTC)))
    earlier = snapshot("a", "2026-12-20T08:10:00Z")
    now = snapshot("b", "2026-12-29T12:10:00Z")
    programs = FakePrograms([(0, "", ""), answer([earlier, now])])
    Keeping(Restic({}, programs), "new", tmp_path).upload(spool, NOW, collected=NOW)
    assert kept(tmp_path) == ["2026-12-20"]


@pytest.mark.parametrize(("until", "is_kept"), [(20, True), (21, False)])
def test_M9_a_day_stays_until_all_of_it_was_collected(
    tmp_path: Path, until: int, is_kept: bool
) -> None:
    """Found on 2026-12-29: its other lines then began a second file, and bin/archive only
    gives back the larger one of the two."""
    spool = spool_with(tmp_path, ("2026-12-20", datetime(2026, 12, 20, 9, tzinfo=UTC)))
    uploads = [snapshot("a", "2026-12-28T23:10:00Z")]
    programs = FakePrograms([(0, "", ""), answer(uploads)])
    collected = datetime(2026, 12, until, 12, tzinfo=UTC)
    Keeping(Restic({}, programs), "new", tmp_path).upload(spool, NOW, collected)
    assert kept(tmp_path) == ["2026-12-20"] * is_kept


def test_M9_nothing_is_removed_when_the_upload_failed(tmp_path: Path) -> None:
    spool = spool_with(tmp_path, ("2026-12-01", datetime(2026, 12, 1, tzinfo=UTC)))
    programs = FakePrograms([(1, "", "Fatal: no connection")])
    with pytest.raises(Exception, match="no connection"):
        Keeping(Restic({}, programs), "new", tmp_path).upload(spool, NOW, NOW)
    assert kept(tmp_path) == ["2026-12-01"]


def test_M9_a_long_upload_does_not_keep_backups_waiting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Found on 2026-12-29: after days without the storage, there can be 3 GB to bring."""
    taken: list[Path] = []

    @contextmanager
    def only_look(file: Path) -> Iterator[None]:
        taken.append(file)
        yield

    programs = FakePrograms([(0, "", ""), answer([])])
    ours = Keeping(Restic({}, programs), "new", tmp_path)
    monkeypatch.setattr(locks, "only_one_at_a_time", only_look)
    monkeypatch.setattr(archive_command, "keeping", lambda: ours)
    monkeypatch.setattr(archive_command, "UPLOADED", tmp_path / "uploaded")
    monkeypatch.setattr(archive_command, "COLLECTED", tmp_path / "collected")
    assert archive_command.main(["upload"]) == 0
    assert (tmp_path / "uploaded").exists()
    assert taken and locks.WRITING not in taken


def test_M10_the_most_complete_copy_of_each_server_is_read(tmp_path: Path) -> None:
    """On the day that a server was lost, both it and the new one have a part."""
    programs = FakePrograms(
        [
            answer(
                [
                    snapshot("late", "2026-12-28T20:10:00Z", "new"),
                    snapshot("later", "2026-12-28T23:10:00Z", "new"),
                    snapshot("lost", "2026-12-28T14:10:00Z", "old"),
                ]
            ),
            answer([match("late", 10), match("later", 90), match("lost", 50)]),
        ]
    )
    file = tmp_path / "day.gz"
    folder = Path("/days")
    Keeping(Restic({}, programs), "new", folder).read(date(2026, 12, 28), file)
    dumps = [command for command in programs.commands if "dump" in command]
    assert [command[-2:] for command in dumps] == [
        ["lost", "/days/2026-12-28.jsonl"],
        ["later", "/days/2026-12-28.jsonl"],
    ]


def test_M10_a_day_without_a_copy_is_an_error(tmp_path: Path) -> None:
    programs = FakePrograms(
        [answer([snapshot("a", "2026-12-28T23:10:00Z")]), answer([])]
    )
    keeping = Keeping(Restic({}, programs), "new", Path("/days"))
    with pytest.raises(ArchiveMissing, match="2025-01-01.*2026-12-28"):
        keeping.read(date(2025, 1, 1), tmp_path / "day.gz")


def test_M10_parts_are_joined_to_one_file_that_gzip_can_open(tmp_path: Path) -> None:
    file = tmp_path / "day.gz"
    for text in ('{"n":1}', '{"n":2}'):
        sent, packed = RealPrograms().pipe(
            ["echo", text], Keeping.pack_into(file), dict[str, str]()
        )
        assert (sent.returncode, packed.returncode) == (0, 0)
    assert gzip.decompress(file.read_bytes()) == b'{"n":1}\n{"n":2}\n'
    assert subprocess.run(["gzip", "-t", str(file)]).returncode == 0
