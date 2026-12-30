"""The command vps-metrics. Example: vps-metrics print"""

import argparse
import sys
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from vps_backup.programs import RealPrograms
from vps_deploy.web import RealWeb

from vps_metrics import books
from vps_metrics.docker import Docker, RealEngine
from vps_metrics.numbers import as_text
from vps_metrics.server import Server, write_round
from vps_metrics.settings import FILE, Settings

FOLDER = Path("/run/vps-metrics")
BETWEEN_ROUNDS = 15.0  # seconds
PATIENCE = 5.0  # for an app's health, so that a round ends before the next one


def this_server() -> Server:
    return Server(
        settings=Settings.read(FILE),
        docker=Docker(RealEngine()),
        web=RealWeb(PATIENCE),
        certificates=books.Certificates(partial(books.read_expiry, RealPrograms())),
    )


def run_print(server: Server) -> int:
    print(as_text(server.collector().collect(datetime.now(UTC))), end="")
    return 0


def run_service(server: Server) -> int:
    """Until systemd stops it. The role restarts it when the settings change."""
    collector = server.collector()
    while True:
        started = time.monotonic()
        write_round(collector, server, FOLDER, datetime.now(UTC))
        time.sleep(max(1.0, BETWEEN_ROUNDS - (time.monotonic() - started)))


COMMANDS = {"run": run_service, "print": run_print}


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vps-metrics", description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    return COMMANDS[parser.parse_args(arguments).command](this_server())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
