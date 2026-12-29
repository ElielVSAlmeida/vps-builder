"""What the network can reach. One test per requirement (PRD section 6, Network)."""

import json
import re
from typing import Any

import probe
import pytest
from addresses import public_addresses
from conftest import Outside, Server

SSH = 22
UNEXPECTED_PORT = 9999
METADATA = "169.254.169.254"


def ports_for_everyone(settings: dict[str, Any]) -> set[int]:
    """In Cloudflare mode, a stranger gets no answer on the web ports either (N5)."""
    return {80, 443} if settings["web_mode"] == "direct" else set()


def only_web_answers(
    outside: Outside, address: str, answered: set[int], settings: dict[str, Any]
) -> None:
    """In direct mode 80 and 443 always answer, even with no website yet."""
    assert SSH not in answered, "SSH can be reached from outside the tunnel (A1)"
    assert answered == ports_for_everyone(settings)
    assert answered or outside.reaches(address), (
        f"NOT TESTED: neither a port of {address} nor a ping answered, so the scan may "
        "not have reached the server. Does the provider's firewall let ping (ICMP) in?"
    )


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


def test_A1_N1_N5_ipv4_scan_from_outside(
    server: Server, full_scan: Outside, settings: dict[str, Any]
) -> None:
    address = address_to_scan(server, settings, family=4)
    result = full_scan.result(address)
    only_web_answers(full_scan, address, {*result.opened, *result.refused}, settings)


def test_A1_N1_N5_ipv6_scan_from_outside(
    request: pytest.FixtureRequest,
    server: Server,
    full_scan: Outside,
    settings: dict[str, Any],
) -> None:
    if request.config.getoption("--accept-no-ipv6-scan"):
        pytest.skip("NOT TESTED: accepted with --accept-no-ipv6-scan")
    address = address_to_scan(server, settings, family=6)
    result = full_scan.result(address)
    only_web_answers(full_scan, address, {*result.opened, *result.refused}, settings)


def test_H5_firewall_blocks_are_in_the_log(server: Server, full_scan: Outside) -> None:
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
    ports = [f"{port}/tcp" for port in ports_for_everyone(settings)]
    ports.append(f"{settings['wireguard_port']}/udp")
    ipv4 = {f"{port} ALLOW IN Anywhere" for port in ports}
    ipv6 = {f"{port} (v6) ALLOW IN Anywhere (v6)" for port in ports}
    ssh = {
        "22/tcp on wg0 ALLOW IN Anywhere",
        "22/tcp (v6) on wg0 ALLOW IN Anywhere (v6)",
    }
    assert rules == ipv4 | ipv6 | ssh


def test_N3_ports_are_private_unless_an_app_says_otherwise(server: Server) -> None:
    """Asks for a port without an address, on both kinds of network."""
    for network in ("bridge", probe.NETWORK):
        with probe.container(server, "--publish 8080", network) as published:
            shown = json.loads(server.as_root(f"docker inspect {published}"))
            bound = shown[0]["NetworkSettings"]["Ports"]["8080/tcp"]
            assert [port["HostIp"] for port in bound] == ["127.0.0.1"], network


def fetch_probe(address: str) -> str:
    host = f"[{address}]" if ":" in address else address
    patient = "--max-time 5 --retry 5 --retry-connrefused --retry-delay 1"
    return f"curl -s {patient} http://{host}:{UNEXPECTED_PORT}/"


def test_N4_other_public_container_ports_are_blocked(
    request: pytest.FixtureRequest,
    server: Server,
    outside: Outside,
    settings: dict[str, Any],
) -> None:
    """Opens a port to the whole world on purpose, the way a careless app would."""
    without_ipv6 = request.config.getoption("--accept-no-ipv6-scan")
    names = ("public_ipv4",) if without_ipv6 else ("public_ipv4", "public_ipv6")
    addresses = [settings[name] for name in names if name in settings]
    everywhere = " ".join(
        f"--publish {host}:{UNEXPECTED_PORT}:8080" for host in ("0.0.0.0", "[::]")
    )
    with probe.container(server, everywhere):
        for address in addresses:
            answer = server.as_operator(fetch_probe(address))
            assert answer == probe.ANSWER, "NOT TESTED: the server itself sees no port"
            result = outside.try_ports(address, [UNEXPECTED_PORT])
            assert result.opened == result.refused == [], address
            assert outside.reaches(address), f"NOT TESTED: no ping from {address}"


def test_N4_firewall_files_match_the_rules_in_use(server: Server) -> None:
    """What the files bring back at boot must be what is loaded now."""
    counts = server.as_root("""
        iptables -S DOCKER-USER | grep -c '^-A'
        grep -c '^-A DOCKER-USER' /etc/ufw/after.rules
        ip6tables -S DOCKER-USER | grep -c '^-A'
        grep -c '^-A DOCKER-USER' /etc/ufw/after6.rules""").split()
    loaded, written = counts[::2], counts[1::2]
    assert loaded == written, "the files differ from the rules in use, IPv4 or IPv6"


def dropped_packets(server: Server) -> dict[str, int]:
    """How often our rules stopped a container, by the network it wanted to reach."""
    rules = server.as_root(
        "iptables-save --counters -t filter; ip6tables-save --counters -t filter"
    )
    ours = r"\[(\d+):\d+\] -A DOCKER-USER -d (\S+) -i br-\+ -j DROP"
    return {network: int(packets) for packets, network in re.findall(ours, rules)}


def test_N7_N8_containers_cannot_reach_private_addresses(
    server: Server, settings: dict[str, Any]
) -> None:
    """The rule must count the attempt: no answer could also mean that nobody is there."""
    devices = [
        device["wireguard_address"].split("/")[0]
        for person in settings["people"]
        for device in person["devices"]
    ]
    targets = {METADATA: "169.254.0.0/16", "fd00::1": "fc00::/7"}
    targets |= {device: "10.0.0.0/8" for device in devices if device.startswith("10.")}
    with probe.container(server) as stranger:
        for address, network in targets.items():
            before = dropped_packets(server)
            knock = f"nc -z -w 1 {address} 80 && echo reached || true"
            answer = server.as_root(f"docker exec {stranger} sh -c '{knock}'")
            assert answer == "", f"a container reached {address}"
            after = dropped_packets(server)
            assert after[network] > before[network], f"no rule stopped {address}"
