"""Some providers hand over the server with a login for root, and no other account.

Needs the test machines: tests/vm/start
"""

from pathlib import Path
from typing import Any

import bench
import pytest

ONLY_ROOT = """
install -d -m 700 /root/.ssh
install -m 600 /home/ubuntu/.ssh/authorized_keys /root/.ssh/authorized_keys
systemd-run --on-active=2s userdel --force --remove ubuntu
"""


def provider_gives_root(inventory: dict[str, Any]) -> None:
    inventory["servers"]["hosts"]["web1"]["provider_user"] = "root"


@pytest.mark.usefixtures("fresh_server")
def test_A2_server_that_came_with_root_is_taken_over(tmp_path: Path) -> None:
    prepared = bench.ssh(bench.PUBLIC, f"sudo bash -c '{ONLY_ROOT}'")
    assert prepared.returncode == 0, prepared.stderr
    config = bench.config_with(tmp_path, "inventory.yml", provider_gives_root)

    result = bench.apply("--tags", "access", config=config)

    assert result.returncode == 0, result.stdout[-3000:]
    assert bench.ssh(bench.TUNNEL, "true", "root").returncode != 0
    assert bench.as_root("passwd --status root").split()[1] == "L"
    assert not bench.port_answers(22)
