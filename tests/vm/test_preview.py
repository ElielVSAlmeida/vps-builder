"""`bin/apply --check --diff` shows what would change on a fresh server, and changes nothing.

Needs the test machines: tests/vm/start
"""

import bench
import pytest

LEFT_BEHIND = "getent group vps-admins || ls /etc/wireguard/wg0.conf || sudo ufw status | grep ' active'"


@pytest.mark.usefixtures("fresh_server")
def test_preview_of_a_fresh_server() -> None:
    result = bench.apply("--check", "--diff")
    assert result.returncode == 0, result.stdout[-3000:]
    assert bench.ssh(bench.PUBLIC, LEFT_BEHIND).returncode != 0

    secrets = [bench.BENCH / "sudo-password", bench.BENCH / "alice-laptop.wireguard"]
    for secret in (file.read_text().strip() for file in secrets):
        assert secret not in result.stdout, "the preview prints a secret"
    assert "PrivateKey" not in result.stdout, "the preview prints the tunnel's settings"
    assert "$6$" not in result.stdout, "the preview prints a password hash"
