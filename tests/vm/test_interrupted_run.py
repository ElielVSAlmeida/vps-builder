"""A run that stops halfway loses the restarts it still had to do (A4).

The new settings are then on the disk, while the old ones are still running.
Needs the test machines: tests/vm/start
"""

import json
import time

import bench
import make_config
import pytest
from conftest import BOOT_ID

ONLY_ACCESS = ("--tags", "access")
# Only for runs that must fail: a tunnel that works can need 15 seconds after a restart.
QUICK_UNDO = ("-e", "undo_timer_delay=20s", "-e", "ssh_lockdown_patience=10")
MARKER = "/run/vps-builder-unfinished"

pytestmark = pytest.mark.usefixtures("installed_server")


def new_server_key() -> tuple[str, str]:
    """The tunnel stops working once this is loaded: the laptop does not know the new key."""
    key = make_config.new_wireguard_key().private
    return "-e", json.dumps({"wireguard_private_key": key})


def stop_after_writing_the_tunnel_settings(new_key: tuple[str, str]) -> None:
    broken_port = ("-e", "firewall_wireguard_port=70000")
    result = bench.apply(*ONLY_ACCESS, *QUICK_UNDO, *new_key, *broken_port)
    assert result.returncode != 0
    assert "TASK [wireguard : Write the tunnel's settings]" in result.stdout
    assert "RUNNING HANDLER" not in result.stdout


def public_ssh_opens(seconds: int) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if bench.port_answers(22):
            return True
        time.sleep(2)
    return False


def test_A4_next_run_does_not_trust_a_tunnel_with_old_settings() -> None:
    new_key = new_server_key()
    stop_after_writing_the_tunnel_settings(new_key)

    result = bench.apply(*ONLY_ACCESS, *QUICK_UNDO, *new_key)

    assert result.returncode != 0, "it proved a login with settings that are not used"
    assert "Could not log in as alice at 10.90.0.1" in result.stdout
    assert public_ssh_opens(within := 60), f"locked out after {within}s"


def test_A4_restart_after_an_interrupted_run_is_not_a_lockout() -> None:
    stop_after_writing_the_tunnel_settings(new_server_key())
    before = bench.as_root(BOOT_ID)
    bench.as_root("systemd-run --on-active=1s systemctl reboot")

    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        login = bench.ssh(bench.PUBLIC, BOOT_ID, "alice", "alice-laptop")
        if login.returncode == 0 and login.stdout != before:
            return
        time.sleep(3)
    pytest.fail("locked out: public SSH did not open within 150s of the restart")


def test_A4_run_for_the_apps_after_an_interrupted_one_keeps_public_ssh_closed() -> None:
    """It repeats the restart of the tunnel, which starts the undo timer.

    When nothing stopped that timer, SSH was open to the internet five minutes later.
    """
    bench.as_root(f"touch {MARKER}")
    result = bench.apply("--tags", "apps")
    assert "RUNNING HANDLER [undo_timer : Start the undo timer]" in result.stdout
    # Before the result of the run, because a timer left running matters more.
    state = "systemctl is-active vps-undo.timer; systemctl is-enabled vps-undo.timer"
    assert bench.as_root(f"{state}; true").split() == ["inactive", "disabled"]
    assert result.returncode == 0, result.stdout[-3000:]


def test_A4_lost_restarts_are_repeated() -> None:
    bench.as_root(f"touch {MARKER}")
    result = bench.apply(*ONLY_ACCESS)
    assert result.returncode == 0, result.stdout[-3000:]
    for restarted in (
        "undo_timer : Start the undo timer",
        "devsec.hardening.ssh_hardening : Restart sshd",
        "wireguard : Restart WireGuard",
        "updates : Restart the update timers",
        "logs : Restart the journal",
    ):
        assert f"RUNNING HANDLER [{restarted}]" in result.stdout
    assert bench.as_root(f"ls {MARKER} 2>/dev/null || true") == ""
