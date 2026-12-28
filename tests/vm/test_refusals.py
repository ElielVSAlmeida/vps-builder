"""The playbook stops before changing a server it does not support.

Needs a running test machine: tests/vm/start
"""

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
OS_RELEASE = "/usr/lib/os-release"


def run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=PROJECT, capture_output=True, text=True)


def on_vm(script: str) -> None:
    run("ssh", "-F", ".test-vm/ssh_config", "test-vm", script).check_returncode()


@pytest.fixture
def claims_ubuntu_2404() -> Iterator[None]:
    """Cover the version file with one that says 24.04, then uncover it."""
    on_vm(
        f"sed s/26.04/24.04/g {OS_RELEASE} > /tmp/os-release"
        f" && sudo mount --bind /tmp/os-release {OS_RELEASE}"
    )
    yield
    on_vm(f"sudo umount {OS_RELEASE}")


@pytest.mark.usefixtures("claims_ubuntu_2404")
def test_D2_other_ubuntu_version_is_refused() -> None:
    result = run("ansible-playbook", "-i", "tests/vm/inventory.yml", "playbooks/site.yml")
    assert result.returncode != 0
    assert "24.04" in result.stdout, "the message must name what was found"
    assert "26.04" in result.stdout, "the message must name what is supported"
