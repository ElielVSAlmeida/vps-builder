"""B2 to B4: how the program uses the storage."""

import json
import secrets
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_programs import FakePrograms
from vps_backup.preparing import prepare
from vps_backup.rights import can_delete
from vps_backup.settings import region
from vps_backup.state import State
from vps_backup.storage import Restic, StorageError

SECRETS = {
    name: secrets.token_hex(24) for name in ("RESTIC_PASSWORD", "AWS_SECRET_ACCESS_KEY")
}
ADDRESS = "s3:https://s3.eu-central-003.example.com/web1"
ENVIRONMENT = {**SECRETS, "RESTIC_REPOSITORY": ADDRESS, "AWS_ACCESS_KEY_ID": "id"}

type Answer = tuple[int, str, str]
MISSING: Answer = (10, "", "Fatal: repository does not exist")
UPLOADED: Answer = (0, "HTTP/2 200\r\nX-Amz-Version-Id: v7\r\n", "")


def config(identity: str) -> Answer:
    return (0, json.dumps({"id": identity}), "")


def storage(*answers: Answer) -> tuple[Restic, FakePrograms]:
    programs = FakePrograms(list(answers))
    return Restic(ENVIRONMENT, programs), programs


@pytest.fixture
def state(tmp_path: Path) -> State:
    return State(tmp_path / "state.json")


def test_B2_secrets_never_appear_in_a_command() -> None:
    """Everyone on the server can see the arguments of a running program."""
    restic, programs = storage()
    restic.save_output("blog", "postgres", ["docker", "exec", "x", "dump"])
    restic.save_folder("blog", "files", Path("/srv/apps/blog/data/app"))
    restic.clean()
    assert all(SECRETS.items() <= call.environment.items() for call in programs.calls)

    curl = FakePrograms([UPLOADED, (0, "403", "")])
    can_delete(ENVIRONMENT, curl)
    words = [word for command in programs.commands + curl.commands for word in command]
    assert not any(secret in word for word in words for secret in SECRETS.values())


def test_B1_output_of_a_command_is_saved_only_if_the_command_worked() -> None:
    """restic checks that itself, but only with this option instead of a pipe."""
    restic, programs = storage()
    restic.save_output("blog", "postgres", ["dump", "it"])
    command = programs.commands[-1]
    assert command[command.index("--stdin-from-command") + 1 :] == ["--", "dump", "it"]
    assert "app=blog,part=postgres" in command


def test_B4_cleaning_keeps_copies_by_age_and_part() -> None:
    restic, programs = storage()
    restic.clean()
    command = " ".join(programs.commands[0])
    for kept in ("hourly=24h", "daily=7d", "weekly=28d", "monthly=12m"):
        assert f"--keep-within-{kept}" in command
    assert "--group-by tags" in command


def test_M9_cleaning_keeps_an_archive_of_every_day_for_13_months() -> None:
    restic, programs = storage()
    restic.clean()
    apps, archives, prune = (" ".join(command) for command in programs.commands)
    assert "--keep-tag archive" in apps, "the rules of the apps would keep only some"
    assert "--keep-within-daily=13m --tag archive" in archives
    assert prune.endswith("prune")


def test_B1_failure_tells_what_restic_said() -> None:
    restic, _ = storage((1, "", "first line\nFatal: wrong password\n"))
    with pytest.raises(StorageError, match="Fatal: wrong password"):
        restic.save_folder("blog", "files", Path("/srv"))


def test_B1_copies_are_listed_by_app_and_part() -> None:
    """A snapshot without our tags, such as one made by hand, is not ours."""
    ours = {
        "id": "abc",
        "time": "2026-12-29T14:00:05.123456789-03:00",
        "tags": ["app=blog", "part=postgres"],
    }
    restic, _ = storage((0, json.dumps([ours, {"id": "def", "time": ""}]), ""))
    (found,) = restic.copies()
    assert (found.id, found.app, found.part) == ("abc", "blog", "postgres")
    assert found.time.replace(microsecond=0) == datetime(
        2026, 12, 29, 17, 0, 5, tzinfo=UTC
    )


def test_B3_new_storage_is_created_once(state: State) -> None:
    restic, programs = storage(MISSING, (0, "", ""), config("one"))
    assert prepare(restic, state, ADDRESS) is True
    assert "init" in programs.commands[1]

    restic, programs = storage(config("one"))
    assert prepare(restic, state, ADDRESS) is False
    assert len(programs.calls) == 1


@pytest.mark.parametrize("answer", [MISSING, config("another")])
def test_B3_storage_that_disappeared_is_not_replaced(
    state: State, answer: Answer
) -> None:
    """After an attack that hid every backup, a new empty storage would look fine."""
    state.remember_storage(ADDRESS, "one")
    restic, programs = storage(answer)
    with pytest.raises(StorageError, match="disappeared"):
        prepare(restic, state, ADDRESS)
    assert not any("init" in command for command in programs.commands)


def test_B3_storage_that_does_not_answer_is_not_taken_for_a_new_one(
    state: State,
) -> None:
    restic, programs = storage((1, "", "dial tcp: connection refused"))
    with pytest.raises(StorageError, match="connection refused"):
        prepare(restic, state, ADDRESS)
    assert len(programs.calls) == 1


def test_B6_new_server_takes_over_the_storage_of_the_lost_one(state: State) -> None:
    restic, _ = storage(config("one"))
    assert prepare(restic, state, ADDRESS) is False
    assert state.storage(ADDRESS) == "one"


def test_B4_first_copy_of_a_part_is_remembered(tmp_path: Path) -> None:
    early, late = (datetime(2026, 12, day, tzinfo=UTC) for day in (1, 29))
    state = State(tmp_path / "state.json")
    state.remember_copy("blog", "postgres", early)
    state.remember_copy("blog", "postgres", late)
    read_again = State(tmp_path / "state.json")
    assert read_again.first_copy("blog", "postgres") == early
    assert read_again.first_copy("blog", "redis") is None


@pytest.mark.parametrize(("status", "possible"), [("403", False), ("204", True)])
def test_B3_key_that_can_delete_for_good_is_noticed(
    status: str, possible: bool
) -> None:
    programs = FakePrograms([UPLOADED, (0, status, "")])
    assert can_delete(ENVIRONMENT, programs) is possible
    upload, delete, hide = programs.calls
    assert delete.command[-1].endswith("/web1/delete-test?versionId=v7")
    assert hide.command[-1].endswith("/web1/delete-test")
    assert "aws:amz:eu-central-003:s3" in upload.command
    assert SECRETS["AWS_SECRET_ACCESS_KEY"] in upload.text


def test_B3_unclear_answer_about_deleting_is_an_error() -> None:
    programs = FakePrograms([UPLOADED, (0, "503", "")])
    with pytest.raises(StorageError, match="503"):
        can_delete(ENVIRONMENT, programs)


def test_B3_storage_that_keeps_no_versions_is_an_error() -> None:
    """Without versions, hiding a file would delete it."""
    programs = FakePrograms([(0, "HTTP/2 200", "")])
    with pytest.raises(StorageError, match="versions"):
        can_delete(ENVIRONMENT, programs)


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("https://s3.eu-central-003.backblazeb2.com/web1", "eu-central-003"),
        ("https://192.0.2.20:7070/web1", "us-east-1"),
    ],
)
def test_B3_region_is_part_of_the_address(address: str, expected: str) -> None:
    assert region(address) == expected
