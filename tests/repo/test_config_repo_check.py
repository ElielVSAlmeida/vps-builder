"""S1: the config repo's own check finds secrets that are not encrypted."""

import os
import shutil
import subprocess
from pathlib import Path

import fake_leaks
import make_config
import pytest
from conftest import PROJECT

SECRETS = "host_vars/web1/secrets.sops.yml"


def run(folder: Path, *command: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{PROJECT / '.tools'}:{os.environ['PATH']}"}
    return subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True)


@pytest.fixture
def config_repo(tmp_path: Path) -> Path:
    """A copy of the example, with a new age key in place of the example text."""
    folder = tmp_path / "my-servers"
    shutil.copytree(PROJECT / "examples" / "config", folder)
    run(tmp_path, "age-keygen", "-o", "age.txt").check_returncode()
    public = run(tmp_path, "age-keygen", "-y", "age.txt").stdout.strip()
    rules = folder / ".sops.yaml"
    rules.write_text(rules.read_text().replace("AGE_PUBLIC_KEY", public))
    return folder


def test_S1_unencrypted_secrets_file_is_reported(config_repo: Path) -> None:
    result = run(config_repo, "./check-secrets")
    assert result.returncode != 0
    assert f"not encrypted: ./{SECRETS}" in result.stderr


def test_S1_encrypted_secrets_file_is_accepted(config_repo: Path) -> None:
    run(config_repo, "sops", "encrypt", "--in-place", SECRETS).check_returncode()
    result = run(config_repo, "./check-secrets")
    assert result.returncode == 0, result.stdout + result.stderr


def test_S1_secret_in_another_file_is_reported(config_repo: Path) -> None:
    run(config_repo, "sops", "encrypt", "--in-place", SECRETS).check_returncode()
    (config_repo / "notes.yml").write_text(f"token: {fake_leaks.github_token()}\n")
    result = run(config_repo, "./check-secrets")
    assert result.returncode != 0
    assert "leaks found: 1" in result.stdout + result.stderr


def test_S1_config_with_real_keys_is_accepted(tmp_path: Path) -> None:
    """Public keys look a lot like secrets, and the example only has placeholders."""
    make_config.build(tmp_path)
    config = tmp_path / "config"
    shutil.copy(PROJECT / "examples" / "config" / "check-secrets", config)
    result = run(config, "./check-secrets")
    assert result.returncode == 0, result.stdout + result.stderr
