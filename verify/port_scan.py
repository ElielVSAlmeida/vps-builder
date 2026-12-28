"""Tries TCP ports on one address, from wherever it runs.

Uses only the standard library, so it can be sent to another machine:
    ssh somewhere python3 - 192.0.2.10 < verify/port_scan.py
    ssh somewhere python3 - 192.0.2.10 80 443 < verify/port_scan.py
"""

import asyncio
import json
import resource
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

EVERY_PORT = range(1, 65536)
AT_ONCE = 2500
# The system repeats an unanswered attempt after 1 second, so this allows for one lost packet.
PATIENCE = 1.5


@dataclass(frozen=True)
class ScanResult:
    """Ports that accepted a connection, and ports that answered but refused it.

    Every other port gave no answer at all, which is what a closed firewall does.
    """

    opened: list[int] = field(default_factory=list)
    refused: list[int] = field(default_factory=list)


async def try_port(address: str, port: int, result: ScanResult) -> None:
    try:
        async with asyncio.timeout(PATIENCE):
            _, writer = await asyncio.open_connection(address, port)
    except ConnectionRefusedError:
        result.refused.append(port)
    except TimeoutError:
        return
    else:
        result.opened.append(port)
        writer.close()


async def scan(address: str, ports: Iterable[int] = EVERY_PORT) -> ScanResult:
    """Example: asyncio.run(scan("192.0.2.10", [22, 80])).opened"""
    result = ScanResult()
    slots = asyncio.Semaphore(AT_ONCE)

    async def try_when_free(port: int) -> None:
        async with slots:
            await try_port(address, port, result)

    async with asyncio.TaskGroup() as tasks:
        for port in ports:
            tasks.create_task(try_when_free(port))
    result.opened.sort()
    result.refused.sort()
    return result


def allow_open_files(needed: int) -> None:
    """Every attempt counts as an open file, and the usual limit is 1024."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < needed:
        raise SystemExit(f"open file limit is {hard}, but the scan needs {needed}")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, needed), hard))


if __name__ == "__main__":
    allow_open_files(AT_ONCE + 100)
    target, *chosen = sys.argv[1:]
    wanted = [int(port) for port in chosen] or EVERY_PORT
    print(json.dumps(asdict(asyncio.run(scan(target, wanted)))))
