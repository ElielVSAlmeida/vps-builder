"""A throwaway git repo that uses this project's real commit hooks."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
HOOKS = PROJECT / ".githooks"


@dataclass(frozen=True)
class ScratchRepo:
    """Commit text and see whether the hooks let it through.

    Example: ScratchRepo(path, env).commit_file("hello").returncode == 0
    """

    path: Path
    env: dict[str, str]

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        command = ["git", *args]
        return subprocess.run(
            command, cwd=self.path, env=self.env, capture_output=True, text=True
        )

    def set_config(self, key: str, value: str) -> None:
        self.git("config", key, value).check_returncode()

    def commit_file(
        self, text: str, message: str = "add file"
    ) -> subprocess.CompletedProcess[str]:
        (self.path / "settings.yml").write_text(text + "\n")
        self.git("add", "settings.yml").check_returncode()
        return self.git("commit", "-m", message)

    def commit_count(self) -> int:
        return len(self.git("log", "--format=%h").stdout.split())


@pytest.fixture
def scratch_repo(tmp_path: Path) -> ScratchRepo:
    """An empty repo, cut off from the developer's own git settings."""
    isolated = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    folder = tmp_path / "scratch"
    folder.mkdir()
    repo = ScratchRepo(folder, {**os.environ, **isolated})
    repo.git("init", "-q").check_returncode()
    repo.set_config("user.name", "Test")
    repo.set_config("user.email", "test@example.com")
    repo.set_config("core.hooksPath", str(HOOKS))
    return repo
