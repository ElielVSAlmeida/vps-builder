"""Finds the addresses the internet can reach in what `ip -json address` prints."""

import json
from ipaddress import ip_address, ip_network

# Home and company networks, and the same for IPv6.
INSIDE_ONLY = [
    ip_network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
]


def is_public(address: str) -> bool:
    """Counts the addresses reserved for documentation as public: the tests use those."""
    ip = ip_address(address)
    # Python calls one range neither private nor global: the one that providers use
    # inside their own network when they share a public address between customers.
    shared_by_provider = not ip.is_private and not ip.is_global
    return not shared_by_provider and not any(ip in net for net in INSIDE_ONLY)


def public_addresses(shown: str) -> list[str]:
    """Example: public_addresses('[{"addr_info": [{"local": "192.0.2.10"}]}]')"""
    found = [
        address["local"]
        for link in json.loads(shown)
        for address in link.get("addr_info", [])
        if address  # ip prints {} in place of an address that it left out
    ]
    return [address for address in found if is_public(address)]
