"""M10: bin/archive refuses what it does not understand, before it connects anywhere."""

import os
import subprocess
from pathlib import Path

import pytest
from conftest import PROJECT


def archive(folder: Path, *words: str) -> subprocess.CompletedProcess[str]:
    """Runs it in the folder, which also is the config repo."""
    web1 = "{people: [{name: alice}], wireguard_address: 192.0.2.1}"
    (folder / "inventory.yml").write_text(f"servers: {{hosts: {{web1: {web1}}}}}\n")
    never_used = folder / "sudo-password"
    never_used.write_text("it stops before it connects")
    return subprocess.run(
        [PROJECT / "bin/archive", ".", *words],
        cwd=folder,
        env={**os.environ, "ANSIBLE_BECOME_PASSWORD_FILE": str(never_used)},
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "words",
    [
        [],
        ["web1"],
        ["web1", "yesterday"],
        ["--all", "2027-01-15"],
        ["web1", "2027-01-15", "blog"],
    ],
)
def test_M10_other_words_show_how_to_use_it(tmp_path: Path, words: list[str]) -> None:
    result = archive(tmp_path, *words)
    assert result.returncode == 2
    assert result.stderr.startswith("Brings the logs")
    assert "Example: bin/archive" in result.stderr


def test_M10_a_file_that_is_already_here_is_not_replaced(tmp_path: Path) -> None:
    (tmp_path / "web1-2027-01-15.jsonl.gz").write_text("notes")
    result = archive(tmp_path, "web1", "2027-01-15")
    assert result.returncode == 2
    assert "exists already" in result.stderr


def test_M10_a_group_of_servers_is_refused(tmp_path: Path) -> None:
    """All of them would write to the same file."""
    result = archive(tmp_path, "servers", "2027-01-15")
    assert result.returncode != 0
    said = " ".join((result.stdout + result.stderr).split())
    assert "'servers' is not the name of one server. Expected one of: web1" in said
    assert "TASK [Create" not in said
