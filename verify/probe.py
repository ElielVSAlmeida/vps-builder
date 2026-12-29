"""Short-lived containers that prove isolation, by trying what an app must not be able to do.

They use the web server's image, which the server has already, and follow an app's rules.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

import yaml

PROJECT = Path(__file__).resolve().parents[1]
WEB_SETTINGS = PROJECT / "inventory" / "group_vars" / "servers" / "web.yml"
IMAGE = yaml.safe_load(WEB_SETTINGS.read_text())["web_image"]
LIMITS = (
    "--user 1000 --read-only --cap-drop ALL --cap-add NET_BIND_SERVICE"
    " --memory 64m --pids-limit 500"
)
NETWORK = "vps-verify"
ANSWER = "vps-verify-probe"
# If verify is stopped halfway, the container still ends by itself.
LISTEN = f"timeout 300 caddy respond --listen :8080 {ANSWER}"


class Shell(Protocol):
    def as_root(self, script: str) -> str: ...


@contextmanager
def container(
    server: Shell, options: str = "", network: str = NETWORK
) -> Iterator[str]:
    """Run a container that answers on port 8080, until the block ends.

    Example: with container(server, "--publish 8080") as probe: ...
    """
    probe = server.as_root(
        f"""set -eu
        docker network inspect {NETWORK} >/dev/null 2>&1 ||
            docker network create --ipv6 {NETWORK} >/dev/null
        docker run --detach --rm --network {network} {options} {LIMITS} {IMAGE} {LISTEN}"""
    )
    try:
        yield probe.strip()
    finally:
        server.as_root(f"""docker rm --force {probe} >/dev/null 2>&1 || true
            docker network rm --force {NETWORK} >/dev/null 2>&1 || true""")
