"""Changing who may log in, and what happens when the tunnel breaks (A1, A3, A4).

Needs the test machines: tests/vm/start
"""

import time
from pathlib import Path
from typing import Any

import bench
import pytest

EVERYONE = "group_vars/all.yml"
ONLY_ACCESS = ("--tags", "access")


def can_log_in(login: str, key: str, address: str = bench.TUNNEL) -> bool:
    return bench.ssh(address, "true", login, key).returncode == 0


def bob_and_the_phone_leave(everyone: dict[str, Any]) -> None:
    alice, _bob = everyone["people"]
    alice["devices"] = [d for d in alice["devices"] if d["name"] != "phone"]
    everyone["people"] = [alice]


@pytest.mark.usefixtures("installed_server")
def test_A3_removed_device_and_person_are_refused(tmp_path: Path) -> None:
    assert can_log_in("alice", "alice-phone")
    assert can_log_in("bob", "bob-laptop")

    config = bench.config_with(tmp_path, EVERYONE, bob_and_the_phone_leave)
    result = bench.apply(*ONLY_ACCESS, config=config)
    assert result.returncode == 0, result.stdout[-3000:]

    assert not can_log_in("alice", "alice-phone")
    assert not can_log_in("bob", "bob-laptop")
    assert can_log_in("alice", "alice-laptop")
    assert bench.as_root("getent passwd bob || true") == ""
    assert bench.as_root("ls /home").split() == ["alice"]
    peers = bench.as_root("wg show wg0 allowed-ips")
    assert "10.90.0.2/32" in peers
    assert "10.90.0.3/32" not in peers, "the phone can still join the tunnel"


def wrong_laptop_key(everyone: dict[str, Any]) -> None:
    """A real key, but not the one this laptop has: its tunnel stops working."""
    alice = everyone["people"][0]
    laptop, phone = alice["devices"]
    laptop["wireguard_public_key"] = phone["wireguard_public_key"]
    alice["devices"] = [laptop]


@pytest.mark.usefixtures("installed_server")
def test_A4_broken_tunnel_opens_public_ssh_again(tmp_path: Path) -> None:
    assert not bench.port_answers(22), "public SSH should be closed before this test"
    config = bench.config_with(tmp_path, EVERYONE, wrong_laptop_key)
    quick = ("-e", "undo_timer_delay=20s", "-e", "ssh_lockdown_patience=10")
    result = bench.apply(*ONLY_ACCESS, *quick, config=config)
    assert result.returncode != 0
    assert "Public SSH stays open, or opens again within 20s" in result.stdout

    deadline = time.monotonic() + 40
    while not bench.port_answers(22) and time.monotonic() < deadline:
        time.sleep(2)
    for address in (bench.PUBLIC, bench.PUBLIC_IPV6):
        assert can_log_in("alice", "alice-laptop", address), address

    repaired = bench.apply(*ONLY_ACCESS)
    assert repaired.returncode == 0, repaired.stdout[-3000:]
    assert can_log_in("alice", "alice-laptop")
    assert not bench.port_answers(22), "public SSH was not closed again"


@pytest.mark.usefixtures("fresh_server")
def test_A4_first_run_with_the_tunnel_off_can_be_repeated() -> None:
    bench.outside("sudo ip link set wg0 down").check_returncode()
    result = bench.apply(*ONLY_ACCESS, "-e", "ssh_lockdown_patience=10")
    assert result.returncode != 0
    assert "Check that the tunnel is on" in result.stdout
    assert can_log_in("alice", "alice-laptop", bench.PUBLIC), "locked out"

    bench.outside("sudo ip link set wg0 up").check_returncode()
    repeated = bench.apply(*ONLY_ACCESS)
    assert repeated.returncode == 0, repeated.stdout[-3000:]
    assert not bench.port_answers(22), "public SSH is still open"
    assert bench.as_root("getent passwd ubuntu || true") == ""


@pytest.mark.usefixtures("installed_server")
def test_A2_other_keys_in_the_agent_do_not_block_the_login() -> None:
    others = ("key", "alice-phone.other", "bob-laptop", "spare")
    for name in ("alice-phone.other", "spare"):
        file = bench.BENCH / name
        if not file.exists():
            command = ("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(file))
            bench.run(*command).check_returncode()
    keys = [f"-oIdentityFile={bench.BENCH / name}" for name in others]
    config = ("-F", str(bench.BENCH / "ssh_config"))
    login = bench.run("ssh", *keys, *config, "-l", "alice", bench.TUNNEL, "true")
    assert login.returncode == 0, login.stderr
