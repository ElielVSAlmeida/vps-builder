"""B2, B4: how the program calls restic."""

import secrets
import subprocess
from pathlib import Path

import pytest
from vps_backup.storage import Restic, StorageError

SECRETS = {
    name: secrets.token_hex(24) for name in ("RESTIC_PASSWORD", "AWS_SECRET_ACCESS_KEY")
}


class FakePrograms:
    """Stands in for every program on the server. Example: FakePrograms(exit_code=1)"""

    def __init__(self, exit_code: int = 0, error: str = "") -> None:
        self.exit_code = exit_code
        self.error = error
        self.commands: list[list[str]] = []
        self.environments: list[dict[str, str]] = []

    def run(
        self, command: list[str], environment: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        self.environments.append(environment)
        return subprocess.CompletedProcess(command, self.exit_code, "", self.error)


def test_B2_secrets_never_appear_in_a_command() -> None:
    """Everyone on the server can see the arguments of a running program."""
    programs = FakePrograms()
    storage = Restic(SECRETS, programs)
    storage.save_output("blog", "postgres", ["docker", "exec", "x", "dump"])
    storage.save_folder("blog", "files", Path("/srv/apps/blog/data/app"))
    storage.clean()
    words = [word for command in programs.commands for word in command]
    assert not any(secret in word for word in words for secret in SECRETS.values())
    assert all(SECRETS.items() <= seen.items() for seen in programs.environments)


def test_B1_output_of_a_command_is_saved_only_if_the_command_worked() -> None:
    """restic checks that itself, but only with this option instead of a pipe."""
    programs = FakePrograms()
    Restic({}, programs).save_output("blog", "postgres", ["dump", "it"])
    command = programs.commands[-1]
    assert command[command.index("--stdin-from-command") + 1 :] == ["--", "dump", "it"]
    assert "app=blog,part=postgres" in command


def test_B4_cleaning_keeps_copies_by_age_and_part() -> None:
    programs = FakePrograms()
    Restic({}, programs).clean()
    command = " ".join(programs.commands[-1])
    for kept in ("hourly=24h", "daily=7d", "weekly=28d", "monthly=12m"):
        assert f"--keep-within-{kept}" in command
    assert "--group-by tags" in command


def test_B1_failure_tells_what_restic_said() -> None:
    programs = FakePrograms(exit_code=1, error="first line\nFatal: wrong password\n")
    with pytest.raises(StorageError, match="Fatal: wrong password"):
        Restic({}, programs).save_folder("blog", "files", Path("/srv"))
