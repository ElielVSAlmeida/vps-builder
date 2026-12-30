"""H6: bin/verify fails when a setting is unsafe. Each test breaks one on purpose.

Needs the test machines: tests/vm/start
"""

from pathlib import Path
from typing import Any

import bench
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")

SSHD = "/etc/ssh/sshd_config"
JOURNAL = "/etc/systemd/journald.conf.d/90-vps-builder.conf"
LOGS_MOUNT = r"/etc/systemd/system/run-vps\x2dlogs.mount"


@pytest.mark.parametrize(
    ("sabotage", "check"),
    [
        pytest.param(
            f"sed -i 's/^PermitRootLogin no/PermitRootLogin yes/' {SSHD}"
            " && systemctl restart ssh",
            "test_A2_only_keys_and_never_root",
            id="A2_root_login",
        ),
        pytest.param(
            "useradd --create-home mallory",
            "test_A3_only_people_in_the_config_have_an_account",
            id="A3_extra_account",
        ),
        pytest.param(
            "cat /home/bob/.ssh/authorized_keys >> /home/alice/.ssh/authorized_keys",
            "test_A3_only_device_keys_in_the_config_can_log_in",
            id="A3_extra_key",
        ),
        pytest.param(
            "systemctl start vps-undo.timer",
            "test_A4_undo_is_installed_and_not_waiting",
            id="A4_unfinished_run",
        ),
        pytest.param(
            "touch /run/vps-builder-unfinished",
            "test_A4_last_run_reached_the_end",
            id="A4_interrupted_run",
        ),
        pytest.param(
            f"sed -i '/^AuthorizedKeysFile/d' {SSHD}",
            "test_A2_only_keys_and_never_root",
            id="A2_second_key_file",
        ),
        pytest.param(
            "echo 'alice ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/zz-test",
            "test_A5_sudo_needs_a_password",
            id="A5_no_password",
        ),
        pytest.param(
            "ufw allow 9999/tcp",
            "test_N1_firewall_denies_everything_else",
            id="N1_extra_rule",
        ),
        pytest.param(
            "sysctl -w kernel.kptr_restrict=0",
            "test_H1_baseline_is_active",
            id="H1_baseline",
        ),
        pytest.param(
            "timedatectl set-timezone Asia/Tokyo",
            "test_H2_updates_install_at_night",
            id="H2_daytime",
        ),
        pytest.param(
            f"sed -i 's/nofail,//' '{LOGS_MOUNT}' && systemctl daemon-reload",
            "test_H2_nothing_is_left_out_at_the_next_restart",
            id="H2_circle",
        ),
        pytest.param(
            "systemd-run python3 -m http.server 8000",
            "test_H3_only_expected_services_listen",
            id="H3_extra_service",
        ),
        pytest.param(
            "systemctl stop chrony", "test_H4_clock_is_synchronised", id="H4_clock"
        ),
        pytest.param(
            f"sed -i 's/30day/300day/' {JOURNAL}",
            "test_H5_logs_are_kept_30_days_with_a_size_cap",
            id="H5_retention",
        ),
        pytest.param(
            "ufw allow 22/tcp",
            "test_A1_N1_N5_ipv6_scan_from_outside",
            id="A1_public_ssh",
        ),
    ],
)
def test_H6_unsafe_setting_is_reported(sabotage: str, check: str) -> None:
    bench.as_root(sabotage)
    result = bench.verify("-k", check)
    assert result.returncode == 1, "verify passed, or could not run"
    assert f"{check}[ansible://web1]" in result.stdout.split("FAILED")[-1]


def forget_ipv6(inventory: dict[str, Any]) -> None:
    del inventory["servers"]["hosts"]["web1"]["public_ipv6"]


def test_H6_public_address_missing_from_the_config_is_reported(tmp_path: Path) -> None:
    config = bench.config_with(tmp_path, "inventory.yml", forget_ipv6)
    result = bench.verify("-k", "test_A1_N1_N5_ipv6_scan_from_outside", config=config)
    assert result.returncode == 1, "verify passed without scanning IPv6"
    assert f"NOT TESTED: the server has {bench.PUBLIC_IPV6}" in result.stdout
