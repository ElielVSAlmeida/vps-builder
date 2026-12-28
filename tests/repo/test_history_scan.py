"""S8: the CI scan finds what got into the history without the commit hooks."""

import subprocess

import fake_leaks
import pytest
from conftest import HOOKS, ScratchRepo


@pytest.fixture
def unhooked_repo(scratch_repo: ScratchRepo) -> ScratchRepo:
    """A repo whose owner never turned the commit hooks on."""
    scratch_repo.set_config("core.hooksPath", "/dev/null")
    return scratch_repo


def scan_history(repo: ScratchRepo) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [HOOKS / "scan-history"],
        cwd=repo.path,
        env=repo.env,
        capture_output=True,
        text=True,
    )


def test_S8_clean_history_passes(unhooked_repo: ScratchRepo) -> None:
    unhooked_repo.commit_file("hello").check_returncode()
    result = scan_history(unhooked_repo)
    assert result.returncode == 0, result.stderr


def test_S8_deleted_leak_is_found_and_not_printed(unhooked_repo: ScratchRepo) -> None:
    token = fake_leaks.github_token()
    unhooked_repo.commit_file(token).check_returncode()
    unhooked_repo.commit_file("hello").check_returncode()
    result = scan_history(unhooked_repo)
    assert result.returncode != 0
    assert token not in result.stdout + result.stderr


def test_S8_leak_in_an_old_message_is_found(unhooked_repo: ScratchRepo) -> None:
    message = fake_leaks.public_ipv4()
    unhooked_repo.commit_file("hello", message=message).check_returncode()
    result = scan_history(unhooked_repo)
    assert result.returncode != 0
    assert message not in result.stdout + result.stderr


def test_S8_partial_clone_is_refused(unhooked_repo: ScratchRepo) -> None:
    unhooked_repo.commit_file("hello").check_returncode()
    unhooked_repo.commit_file("world").check_returncode()
    shallow = unhooked_repo.path.parent / "shallow"
    origin = f"file://{unhooked_repo.path}"
    unhooked_repo.git("clone", "--depth=1", origin, str(shallow)).check_returncode()
    result = scan_history(ScratchRepo(shallow, unhooked_repo.env))
    assert result.returncode != 0
    assert "shallow" in result.stderr


def test_S8_personal_email_of_an_old_commit_is_found(
    unhooked_repo: ScratchRepo,
) -> None:
    email = fake_leaks.personal_email()
    unhooked_repo.set_config("user.email", email)
    unhooked_repo.commit_file("hello").check_returncode()
    result = scan_history(unhooked_repo)
    assert result.returncode != 0
    assert email not in result.stdout + result.stderr
