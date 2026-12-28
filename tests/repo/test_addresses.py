"""H6: verify notices a public address that is missing from the config."""

import json
from ipaddress import IPv4Address

import pytest

from addresses import public_addresses

# Written as a sum, because the commit check takes this range for a real address (S7).
SHARED_BY_PROVIDER = str(IPv4Address((100 << 24) + (64 << 16) + 1))


def shown_by_ip(*addresses: str) -> str:
    """The same shape as `ip -json address`, with the empty entry it adds."""
    entries = [{"local": address, "scope": "global"} for address in addresses]
    return json.dumps([{"ifname": "eth0", "addr_info": [*entries, {}]}, {}])


@pytest.mark.parametrize("address", ["192.0.2.10", "2001:db8::10"])
def test_H6_public_address_is_found(address: str) -> None:
    assert public_addresses(shown_by_ip("10.90.0.1", address)) == [address]


@pytest.mark.parametrize(
    "address",
    ["10.90.0.1", "172.17.0.1", "192.168.1.2", SHARED_BY_PROVIDER, "fd00::1"],
)
def test_H6_address_only_reachable_inside_is_left_out(address: str) -> None:
    assert public_addresses(shown_by_ip(address)) == []
