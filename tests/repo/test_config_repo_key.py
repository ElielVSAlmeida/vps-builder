"""S4: the key that decrypts the config repo is replaced with the guide's own commands."""

import os
import re
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
TOOLS = PROJECT / ".tools"
HEADING = "### Replace the key that decrypts `my-servers`"
KEYS = Path(".config/sops/age/keys.txt")
FILES = ("group_vars/all.sops.yml", "apps/web1/blog.sops.yml")


def guide_commands() -> list[str]:
    section = (PROJECT / "docs/setup.md").read_text().split(HEADING)[1]
    return re.findall(r"```sh\n(.*?)```", section.split("\n### ")[0], re.S)


class Owner:
    """A person with a home folder and a config repo. Example: Owner(tmp_path).run("ls")"""

    def __init__(self, folder: Path) -> None:
        self.home = folder / "home"
        self.config = folder / "my-servers"
        (self.home / KEYS).parent.mkdir(parents=True)
        self.config.mkdir()

    def run(self, script: str) -> subprocess.CompletedProcess[str]:
        known = {"HOME": str(self.home), "PATH": f"{TOOLS}:{os.environ['PATH']}"}
        shell = ["bash", "-euc", script]
        return subprocess.run(
            shell, cwd=self.config, env=known, capture_output=True, text=True
        )

    def trust(self, public_key: str) -> None:
        rule = (
            f"creation_rules:\n  - path_regex: \\.sops\\.yml$\n    age: {public_key}\n"
        )
        (self.config / ".sops.yaml").write_text(rule)

    def public_keys(self) -> list[str]:
        text = (self.home / KEYS).read_text()
        return re.findall(r"^# public key: (\S+)$", text, re.M)


@pytest.fixture
def owner(tmp_path: Path) -> Owner:
    owner = Owner(tmp_path)
    owner.run(f"age-keygen -o ~/{KEYS}").check_returncode()
    owner.trust(owner.public_keys()[0])
    for number, file in enumerate(FILES):
        (owner.config / file).parent.mkdir(parents=True, exist_ok=True)
        (owner.config / file).write_text(f"example: number {number}\n")
        owner.run(f"sops encrypt --in-place {file}").check_returncode()
    return owner


def test_S4_config_repo_gets_a_new_key(owner: Owner) -> None:
    make_key, encrypt_again = guide_commands()
    old_files = [(owner.config / file).read_text() for file in FILES]

    made = owner.run(make_key)
    made.check_returncode()
    _old, new = owner.public_keys()
    assert new in made.stderr, "the guide says that it prints the public key"
    owner.trust(new)
    again = owner.run(encrypt_again)
    assert again.returncode == 0, again.stderr

    keys = (owner.home / KEYS).read_text()
    second = keys.index("# created", 1)
    (owner.home / KEYS).write_text(keys[second:])
    for number, file in enumerate(FILES):
        assert owner.run(f"sops decrypt {file}").stdout == f"example: number {number}\n"

    (owner.home / KEYS).write_text(keys[:second])
    for old_text, file in zip(old_files, FILES, strict=True):
        assert owner.run(f"sops decrypt {file}").returncode != 0, "the old key works"
        (owner.config / file).write_text(old_text)
        assert owner.run(f"sops decrypt {file}").returncode == 0, "NOT TESTED"
