"""B5: bin/restore refuses what it does not understand, before it connects anywhere."""

import os
import subprocess
from pathlib import Path

import pytest
from conftest import PROJECT


def restore(*words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bin/restore", *words], cwd=PROJECT, capture_output=True, text=True
    )


@pytest.fixture
def config(tmp_path: Path) -> str:
    # What Ansible needs to know about a server before it runs the first step.
    web1 = "{people: [{name: alice}], wireguard_address: 192.0.2.1}"
    servers = f"servers: {{hosts: {{web1: {web1}}}}}\n"
    (tmp_path / "inventory.yml").write_text(servers)
    return str(tmp_path)


def test_B5_a_folder_without_a_config_is_refused(tmp_path: Path) -> None:
    result = restore(str(tmp_path), "web1")
    assert result.returncode == 2
    assert "no inventory.yml" in result.stderr


@pytest.mark.parametrize(
    "words",
    [
        [],
        ["--yes"],
        ["web1", "blog", "shop"],
        ["web1", "blog", "--newest"],
    ],
)
def test_B5_other_words_show_how_to_use_it(config: str, words: list[str]) -> None:
    result = restore(config, *words)
    assert result.returncode == 2
    assert result.stderr.startswith("Replaces the data")
    assert "Example: bin/restore" in result.stderr


def test_B5_a_group_of_servers_is_refused(config: str) -> None:
    """Ansible would restore all of them."""
    never_used = Path(config) / "sudo-password"
    never_used.write_text("it stops before it connects")
    environment = {**os.environ, "ANSIBLE_BECOME_PASSWORD_FILE": str(never_used)}
    result = subprocess.run(
        ["bin/restore", config, "servers", "--yes"],
        cwd=PROJECT,
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    said = " ".join((result.stdout + result.stderr).split())
    assert "'servers' is not the name of one server. Expected one of: web1" in said
    assert "TASK [Remember" not in said


def test_B5_a_time_that_is_missing_is_named(config: str) -> None:
    result = restore(config, "web1", "blog", "--at")
    assert result.returncode != 0
    assert "--at needs a time" in result.stderr


def test_B6_starting_fresh_is_for_one_app(config: str) -> None:
    """For all apps at once, a typing mistake would give up every old backup."""
    result = restore(config, "web1", "--start-fresh")
    assert result.returncode == 2
    assert "needs the name of one app" in result.stderr
