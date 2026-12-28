"""S7: real domains and server names, matched against the owner's private list.

No pattern can tell a real domain from any other, so the list lives in the
private config repo and this repo only knows its path (vpsbuilder.privateNames).
"""

from pathlib import Path

import pytest
from conftest import ScratchRepo


@pytest.fixture
def repo_with_list(scratch_repo: ScratchRepo, tmp_path: Path) -> ScratchRepo:
    names = tmp_path / "private-names.txt"
    names.write_text("# servers\nshop.example.org\n\nmy-first-vps\n")
    scratch_repo.set_config("vpsbuilder.privateNames", str(names))
    return scratch_repo


@pytest.mark.parametrize("text", ["host: shop.example.org", "MY-FIRST-VPS"])
def test_S7_listed_name_in_a_file_is_blocked(
    repo_with_list: ScratchRepo, text: str
) -> None:
    result = repo_with_list.commit_file(text)
    assert result.returncode != 0
    assert "settings.yml:1" in result.stderr
    assert text not in result.stderr


def test_S7_listed_name_in_the_message_is_blocked(repo_with_list: ScratchRepo) -> None:
    result = repo_with_list.commit_file("hello", message="fix my-first-vps")
    assert result.returncode != 0


def test_S7_unlisted_name_is_allowed(repo_with_list: ScratchRepo) -> None:
    result = repo_with_list.commit_file("host: www.example.com")
    assert result.returncode == 0, result.stderr


def test_S7_unreadable_list_blocks_the_commit(scratch_repo: ScratchRepo) -> None:
    scratch_repo.set_config("vpsbuilder.privateNames", "/nonexistent/names.txt")
    result = scratch_repo.commit_file("hello")
    assert result.returncode != 0
    assert "/nonexistent/names.txt" in result.stderr


def test_S7_missing_list_setting_warns(scratch_repo: ScratchRepo) -> None:
    result = scratch_repo.commit_file("hello")
    assert result.returncode == 0
    assert "vpsbuilder.privateNames" in result.stderr
