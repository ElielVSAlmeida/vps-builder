"""H6: bin/verify never passes without having checked a server."""

import os
import subprocess
from pathlib import Path

from conftest import PROJECT


def test_H6_no_server_in_the_group_is_a_failure(tmp_path: Path) -> None:
    (tmp_path / "inventory.yml").write_text("webservers: {hosts: {web1: {}}}\n")
    password = tmp_path / "password"
    password.write_text("unused")
    result = subprocess.run(
        ["bin/verify", str(tmp_path)],
        cwd=PROJECT,
        env={**os.environ, "ANSIBLE_BECOME_PASSWORD_FILE": str(password)},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, result.stdout
    assert "'servers'" in result.stdout + result.stderr
