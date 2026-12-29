"""S7: secrets and server details are blocked before the commit exists."""

import shutil
from pathlib import Path

import fake_leaks
import pytest
from conftest import HOOKS, ScratchRepo

LEAKS = {
    "github-token": fake_leaks.github_token(),
    "wireguard-config": fake_leaks.wireguard_config(),
    "wireguard-yaml": fake_leaks.wireguard_yaml(),
    "public-ipv4": fake_leaks.public_ipv4(),
    "address-in-a-provider-network": fake_leaks.provider_ipv4(),
    "public-ipv6": fake_leaks.public_ipv6(),
    "personal-email": fake_leaks.personal_email(),
    "sops-value": fake_leaks.sops_value(),
    "ansible-vault": fake_leaks.ansible_vault(),
    "age-file": fake_leaks.age_file(),
    "password-hash": fake_leaks.password_hash(),
}

ALLOWED = [
    "server: 192.0.2.10",
    "server: 198.51.100.7",
    "server: 203.0.113.9",
    "server: 2001:db8::10",
    "bind: 127.0.0.1",
    "bind: 0.0.0.0",
    "tunnel: 10.8.0.1/24",
    "bridge: 172.17.0.1",
    "metadata: 169.254.169.254",
    "the network that providers share: 100.64.0.0/10",
    "contact: admin@example.com",
    "author: 1+someone@users.noreply.github.com",
    "committer of merges made on github.com: noreply@github.com",
    "uses: actions/checkout@v4.2.2",
]


@pytest.mark.parametrize("leak", LEAKS.values(), ids=LEAKS.keys())
def test_S7_leak_in_a_file_is_blocked(scratch_repo: ScratchRepo, leak: str) -> None:
    result = scratch_repo.commit_file(leak)
    assert result.returncode != 0
    assert scratch_repo.commit_count() == 0


def test_S7_ssh_private_key_is_blocked(
    scratch_repo: ScratchRepo, tmp_path: Path
) -> None:
    result = scratch_repo.commit_file(fake_leaks.ssh_private_key(tmp_path))
    assert result.returncode != 0


@pytest.mark.parametrize("text", ALLOWED)
def test_S9_made_up_value_is_allowed(scratch_repo: ScratchRepo, text: str) -> None:
    result = scratch_repo.commit_file(text)
    assert result.returncode == 0, result.stderr


def test_S7_leak_marked_as_allowed_is_still_blocked(scratch_repo: ScratchRepo) -> None:
    marked = fake_leaks.github_token() + "  # betterleaks:allow gitleaks:allow"
    assert scratch_repo.commit_file(marked).returncode != 0


def test_S7_leak_in_the_commit_message_is_blocked(scratch_repo: ScratchRepo) -> None:
    result = scratch_repo.commit_file("hello", message=fake_leaks.public_ipv4())
    assert result.returncode != 0


def test_S7_personal_commit_email_is_blocked(scratch_repo: ScratchRepo) -> None:
    scratch_repo.set_config("user.email", fake_leaks.personal_email())
    assert scratch_repo.commit_file("hello").returncode != 0


def test_S8_blocked_leak_is_not_printed(scratch_repo: ScratchRepo) -> None:
    token = fake_leaks.github_token()
    result = scratch_repo.commit_file(token)
    assert "github-pat" in result.stdout + result.stderr
    assert token not in result.stdout + result.stderr


def test_S7_commit_is_refused_when_the_scanner_is_missing(
    scratch_repo: ScratchRepo, tmp_path: Path
) -> None:
    hooks_without_scanner = tmp_path / "elsewhere" / ".githooks"
    shutil.copytree(HOOKS, hooks_without_scanner)
    scratch_repo.set_config("core.hooksPath", str(hooks_without_scanner))
    scratch_repo.env["PATH"] = "/usr/bin:/bin"
    result = scratch_repo.commit_file("hello")
    assert result.returncode != 0
    assert "betterleaks" in result.stderr
