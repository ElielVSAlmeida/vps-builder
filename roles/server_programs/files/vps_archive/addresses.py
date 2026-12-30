"""Shortens visitors' addresses, so that they no longer lead to a person (M9)."""

import re
from ipaddress import ip_address, ip_network

# Of the server itself, of its containers and of the operator's devices.
LOCAL = [
    ip_network(text)
    for text in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::/127",
        "fc00::/7",
        "fe80::/10",
    )
]
KEPT = {4: 24, 6: 48}  # bits

# Neither may start in the middle of a word, unless that is a line break written as \n.
IPV4 = re.compile(r"(?:(?<![\w.])|(?<=\\[nrt]))(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\d)")
# "?>" takes all of it or nothing, so not the first half of ::ffff:203.0.113.0.
IPV6 = re.compile(
    r"(?:(?<![\w.:])|(?<=\\[nrt])|(?<=[A-Za-z_]:))"
    r"(?=[0-9A-Fa-f]*:[0-9A-Fa-f]*:)(?>[0-9A-Fa-f:]+)(?!\w|\.\d)"
)


def _short(found: re.Match[str]) -> str:
    """What does not turn out to be an address stays as it is, such as 12:30:45."""
    text = found[0]
    end = ":" if text.endswith(":") and not text.endswith("::") else ""
    try:
        address = ip_address(text.removesuffix(end))
    except ValueError:
        return text
    if any(address in local for local in LOCAL if local.version == address.version):
        return text
    network = ip_network((address, KEPT[address.version]), strict=False)
    return f"{network.network_address}{end}"


def shorten(text: str) -> str:
    """Keeps the network, which still tells the provider and often the country.

    Example: shorten("from 203.0.113.77") == "from 203.0.113.0"
    """
    return IPV6.sub(_short, IPV4.sub(_short, text))
