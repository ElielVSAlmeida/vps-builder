"""What the network can reach. One test per requirement (PRD section 6, Network)."""

from typing import Any

import pytest
from addresses import public_addresses
from conftest import OutsideScan, Server
from port_scan import ScanResult

PUBLIC_PORTS = {80, 443}
SSH = 22


def answers_only_where_allowed(result: ScanResult) -> None:
    """The firewall lets 80 and 443 through, so these always answer, even with no website yet."""
    answered = {*result.opened, *result.refused}
    assert (
        answered
    ), "NOT TESTED: no port answered, so the scan did not reach the server"
    assert SSH not in answered, "SSH can be reached from outside the tunnel (A1)"
    assert answered == PUBLIC_PORTS


def address_to_scan(server: Server, settings: dict[str, Any], family: int) -> str:
    """The address in the config. Skips only if the server really has none of this kind."""
    name = f"public_ipv{family}"
    if name in settings:
        return settings[name]
    shown = server.as_operator(f"ip -{family} -json address show scope global")
    found = public_addresses(shown)
    assert (
        not found
    ), f"NOT TESTED: the server has {', '.join(found)}, but {name} is not in the config"
    pytest.skip(f"this server has no public IPv{family} address")


def test_A1_N1_ipv4_scan_from_outside(
    server: Server, outside_scan: OutsideScan, settings: dict[str, Any]
) -> None:
    address = address_to_scan(server, settings, family=4)
    answers_only_where_allowed(outside_scan.result(address))


def test_A1_N1_ipv6_scan_from_outside(
    request: pytest.FixtureRequest,
    server: Server,
    outside_scan: OutsideScan,
    settings: dict[str, Any],
) -> None:
    if request.config.getoption("--accept-no-ipv6-scan"):
        pytest.skip("NOT TESTED: accepted with --accept-no-ipv6-scan")
    address = address_to_scan(server, settings, family=6)
    answers_only_where_allowed(outside_scan.result(address))


def test_H5_firewall_blocks_are_in_the_log(
    server: Server, outside_scan: OutsideScan
) -> None:
    """The scan above was blocked tens of thousands of times, so some must be logged."""
    blocks = "journalctl --dmesg --since=-15min -g 'UFW BLOCK' -n 1 --no-pager -q"
    assert server.as_root(blocks)


def test_N1_firewall_denies_everything_else(
    server: Server, settings: dict[str, Any]
) -> None:
    status = server.as_root("ufw status verbose").splitlines()
    assert status[0] == "Status: active"
    policy = next(line for line in status if line.startswith("Default:"))
    assert policy.startswith("Default: deny (incoming), allow (outgoing)")
    # It says "disabled" while the server does not forward traffic at all.
    assert policy.endswith(("deny (routed)", "disabled (routed)"))
    rules = {" ".join(line.split()) for line in status if "ALLOW" in line}
    ports = ["80/tcp", "443/tcp", f"{settings['wireguard_port']}/udp"]
    ipv4 = {f"{port} ALLOW IN Anywhere" for port in ports}
    ipv6 = {f"{port} (v6) ALLOW IN Anywhere (v6)" for port in ports}
    ssh = {
        "22/tcp on wg0 ALLOW IN Anywhere",
        "22/tcp (v6) on wg0 ALLOW IN Anywhere (v6)",
    }
    assert rules == ipv4 | ipv6 | ssh
