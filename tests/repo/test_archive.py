"""M9: the long-term copy has every line once, and no complete visitor address."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fake_programs import FakePrograms
from vps_archive.addresses import shorten
from vps_archive.collecting import Archive
from vps_archive.docker_logs import LogFolder
from vps_archive.journal import Journal
from vps_archive.numbers import parse
from vps_archive.spool import Spool

DAY = "2026-12-29"


def docker_line(second: int, text: str, day: str = DAY) -> str:
    time = f"{day}T12:00:{second:02}.000000001Z"
    return json.dumps({"log": f"{text}\n", "stream": "stdout", "time": time}) + "\n"


def texts(log: Path, since: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    folder = LogFolder(log, since)
    found = [entry.text.rstrip("\n") for entry in folder.read()]
    return found, folder.position


@pytest.mark.parametrize(
    ("text", "shortened"),
    [
        ('"client_ip":"203.0.113.77"', '"client_ip":"203.0.113.0"'),
        ("203.0.113.77:51234 said", "203.0.113.0:51234 said"),
        ('"2001:db8:12:34::9"', '"2001:db8:12::"'),
        ("[2001:db8:12:34::9]:443", "[2001:db8:12::]:443"),
        ("from 2001:db8:12:34::9: refused", "from 2001:db8:12::: refused"),
        ("::ffff:203.0.113.77", "::ffff:203.0.113.0"),
        ("64:ff9b::203.0.113.77", "64:ff9b::203.0.113.0"),
        ("client:203.0.113.77", "client:203.0.113.0"),
        ("source:2001:db8:12:34::9", "source:2001:db8:12::"),
        (r"first\n203.0.113.77\n", r"first\n203.0.113.0\n"),
        (
            "X-Forwarded-For: 203.0.113.77, 198.51.100.9",
            "X-Forwarded-For: 203.0.113.0, 198.51.100.0",
        ),
        # Of the server itself, so nobody's.
        (
            "172.18.0.5:8080 and 10.90.0.2 and ::1",
            "172.18.0.5:8080 and 10.90.0.2 and ::1",
        ),
        ("at 12:30:45, std::string, 999.1.1.1", "at 12:30:45, std::string, 999.1.1.1"),
    ],
)
def test_M9_visitor_addresses_are_shortened_wherever_they_are(
    text: str, shortened: str
) -> None:
    assert shorten(text) == shortened


def test_M9_every_line_is_read_once_although_docker_renames_the_files(
    tmp_path: Path,
) -> None:
    log = tmp_path / "abc-json.log"
    log.write_text(docker_line(1, "one") + docker_line(2, "two"))
    found, position = texts(log, {})
    assert found == ["one", "two"]
    assert texts(log, position)[0] == []

    with log.open("a") as file:
        file.write(docker_line(3, "three"))
    log.rename(tmp_path / "abc-json.log.1")
    log.write_text(docker_line(4, "four") + '{"log": "half a li')
    found, position = texts(log, position)
    assert found == ["three", "four"], "and not the line that is still being written"

    log.write_text(docker_line(4, "four") + docker_line(5, "five"))
    assert texts(log, position)[0] == ["five"]


def test_M9_after_a_long_break_all_that_docker_still_has_is_read(
    tmp_path: Path,
) -> None:
    log = tmp_path / "abc-json.log"
    log.write_text(docker_line(1, "one"))
    _, position = texts(log, {})
    log.write_text(docker_line(9, "nine"))
    (tmp_path / "abc-json.log.1").write_text(docker_line(8, "eight"))
    (tmp_path / "abc-json.log.2").write_text(docker_line(7, "seven"))
    assert texts(log, position)[0] == ["seven", "eight", "nine"]


def test_M9_files_that_begin_with_the_same_long_text_are_all_read(
    tmp_path: Path,
) -> None:
    """Found on 2026-12-29: Docker writes the time after the text, so only that differs."""
    same = "the same warning again and again " * 20
    log = tmp_path / "abc-json.log"
    log.write_text(docker_line(5, same) + docker_line(6, "new"))
    (tmp_path / "abc-json.log.1").write_text(docker_line(3, same))
    (tmp_path / "abc-json.log.2").write_text(docker_line(1, same))
    found, position = texts(log, {})
    assert len(found) == 4

    log.rename(tmp_path / "abc-json.log.1")
    log.write_text(docker_line(8, same) + docker_line(9, "newest"))
    assert texts(log, position)[0] == [same, "newest"]


def test_M9_a_log_that_disappears_is_no_problem(tmp_path: Path) -> None:
    """A deploy removes the container of the version before, with its log."""
    assert texts(tmp_path / "gone-json.log", {"first_line": "x", "offset": 3})[0] == []


def journal_line(**fields: Any) -> str:
    known = {"__CURSOR": "c2", "__REALTIME_TIMESTAMP": "1798545600000000"}
    return json.dumps({**known, "_SYSTEMD_UNIT": "ssh.service", **fields})


def test_M9_the_servers_own_log_goes_on_where_it_was() -> None:
    said = journal_line(MESSAGE="Accepted", SYSLOG_IDENTIFIER="sshd")
    programs = FakePrograms(
        [(0, f"{said}\n{journal_line(MESSAGE=[72, 195, 40])}\n", "")]
    )
    journal = Journal(programs)
    journal.position = {"cursor": "c1"}
    first, second = journal.read()
    assert (first.source, first.text) == (
        {"unit": "ssh.service", "program": "sshd"},
        "Accepted",
    )
    assert first.time == datetime(2026, 12, 29, 12, tzinfo=UTC)
    assert second.text == "H\N{REPLACEMENT CHARACTER}("
    assert "--after-cursor=c1" in programs.commands[0]
    assert journal.position == {"cursor": "c2"}


def test_M9_after_a_long_break_the_servers_log_is_read_in_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("vps_archive.journal.LINES", 2)
    line = journal_line(MESSAGE="x")
    programs = FakePrograms([(0, f"{line}\n{line}\n", ""), (0, f"{line}\n", "")])
    assert len(list(Journal(programs).read())) == 3
    first, second = programs.commands
    assert "--since=-1h" in first
    assert "--after-cursor=c2" in second


@pytest.mark.parametrize(("steps", "is_behind"), [(1, True), (2, False)])
def test_M9_it_is_known_when_the_servers_log_was_not_read_to_its_end(
    monkeypatch: pytest.MonkeyPatch, steps: int, is_behind: bool
) -> None:
    monkeypatch.setattr("vps_archive.journal.LINES", 2)
    monkeypatch.setattr("vps_archive.journal.STEPS", steps)
    line = journal_line(MESSAGE="x")
    programs = FakePrograms([(0, f"{line}\n{line}\n", ""), (0, f"{line}\n", "")])
    journal = Journal(programs)
    list(journal.read())
    assert journal.is_behind == is_behind


def test_M9_numbers_are_read_from_prometheus_text() -> None:
    text = (
        '# HELP x y\nx{path="a b"} 1.5\nweb_requests_total 3\nnode_scrape_ok 1\nbad\n'
    )
    assert parse(text) == {
        'x{path="a b"}': 1.5,
        "web_requests_total": 3,
        "node_scrape_ok": 1,
    }


class FakeNumbers:
    def read(self) -> dict[str, float]:
        return {"vps_app_healthy": 1}


def archive(folder: Path, log: Path, most: int = 10_000) -> Archive:
    entry = {"labels": {"__path__": str(log), "app": "blog", "container": "web"}}
    targets = folder / "containers.json"
    targets.write_text(json.dumps([entry]))
    parts = (Journal(FakePrograms()), FakeNumbers(), Spool(folder / "days", most))
    return Archive(targets, *parts, folder / "position.json")


def saved(folder: Path, day: str = DAY) -> list[dict[str, Any]]:
    lines = (folder / "days" / f"{day}.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def test_M9_a_day_is_one_file_that_any_program_can_read(tmp_path: Path) -> None:
    log = tmp_path / "abc-json.log"
    log.write_text(
        docker_line(1, "from 203.0.113.77") + docker_line(1, "next", day="2026-12-30")
    )
    now = datetime(2026, 12, 30, 12, tzinfo=UTC)
    for _ in range(2):  # the second run finds nothing new but the numbers
        assert archive(tmp_path, log).collect(now) == []
    (line,) = saved(tmp_path)
    assert line["text"] == "from 203.0.113.0"
    assert (line["app"], line["container"]) == ("blog", "web")
    assert datetime.fromisoformat(line["time"]).day == 29
    later = saved(tmp_path, "2026-12-30")
    assert [entry.get("text", entry.get("numbers")) for entry in later] == [
        "next",
        {"vps_app_healthy": 1},
        {"vps_app_healthy": 1},
    ]


def test_M9_a_source_that_fails_neither_stops_nor_repeats_the_others(
    tmp_path: Path,
) -> None:
    log = tmp_path / "abc-json.log"
    log.write_text(docker_line(1, "one"))
    (tmp_path / "broken").mkdir()  # reading a folder fails
    now = datetime(2026, 12, 29, 12, tzinfo=UTC)
    for _ in range(2):
        run = archive(tmp_path, log)
        targets = json.loads((tmp_path / "containers.json").read_text())
        broken = {
            "__path__": str(tmp_path / "broken"),
            "app": "shop",
            "container": "web",
        }
        text = json.dumps([{"labels": broken}, *targets])
        (tmp_path / "containers.json").write_text(text)
        (problem,) = run.collect(now)
        assert problem.startswith("shop/web: IsADirectoryError")
    assert [line["text"] for line in saved(tmp_path) if "text" in line] == ["one"]


def test_M9_the_server_knows_until_when_everything_was_collected(
    tmp_path: Path,
) -> None:
    """Found on 2026-12-29: only uploads were watched, which go on without anything new."""
    log = tmp_path / "abc-json.log"
    log.write_text(docker_line(1, "one"))
    good, later = (datetime(2026, 12, 29, hour, tzinfo=UTC) for hour in (12, 13))
    assert archive(tmp_path, log).collect(good) == []
    collected = tmp_path / "collected"
    assert collected.stat().st_mtime == good.timestamp()

    run = archive(tmp_path, log)
    (tmp_path / "containers.json").unlink()
    assert len(run.collect(later)) == 1
    assert collected.stat().st_mtime == good.timestamp()


def test_M9_one_noisy_app_cannot_fill_the_disk(tmp_path: Path) -> None:
    log = tmp_path / "abc-json.log"
    log.write_text("".join(docker_line(n, "x" * 100) for n in range(50)))
    now = datetime(2026, 12, 29, 12, tzinfo=UTC)
    archive(tmp_path, log, most=1000).collect(now)
    with log.open("a") as file:
        file.write(docker_line(51, "y"))
    archive(tmp_path, log, most=1000).collect(now)
    said = [line.get("text", "") for line in saved(tmp_path) if "numbers" not in line]
    assert len(said) < 12
    assert "left out" in said[-1]
    assert sum("left out" in text for text in said) == 1


def test_M9_a_storage_that_is_away_for_weeks_does_not_fill_the_disk(
    tmp_path: Path,
) -> None:
    spool = Spool(tmp_path)
    for day in ("2026-12-27", "2026-12-28", "2026-12-29"):
        (tmp_path / f"{day}.jsonl").write_text("x" * 100)
    assert spool.make_room(most=250) == ["2026-12-27"]
    assert spool.make_room(most=50) == ["2026-12-28"], "and never the newest"
    assert spool.make_room(most=50) == []


def test_M9_a_line_that_a_power_cut_left_does_not_spoil_the_next(
    tmp_path: Path,
) -> None:
    (tmp_path / f"{DAY}.jsonl").write_text('{"text": "ha')
    spool = Spool(tmp_path)
    spool.add(datetime(2026, 12, 29, 12, tzinfo=UTC), {"text": "whole"})
    spool.close()
    half, whole = (tmp_path / f"{DAY}.jsonl").read_text().splitlines()
    assert (half, json.loads(whole)["text"]) == ('{"text": "ha', "whole")
