"""The command vps-backup. Example: vps-backup copy blog"""

import argparse
import fcntl
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from vps_backup.copying import Failure, copy_app
from vps_backup.settings import Settings
from vps_backup.storage import RealPrograms, Restic, StorageError

LOCK = Path("/run/vps-backup.lock")


@contextmanager
def only_one_at_a_time() -> Iterator[None]:
    """Wait until no other vps-backup runs. The lock ends with the program, even a killed one."""
    with LOCK.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def report(event: str, **details: str) -> None:
    """One line for the server's log."""
    print(json.dumps({"event": event, **details}), flush=True)


def copy(settings: Settings, storage: Restic, only: str | None) -> list[Failure]:
    apps = [settings.app(only)] if only else settings.apps
    failures = []
    for app in apps:
        failed = copy_app(app, storage)
        failures += failed
        report("copied" if not failed else "incomplete", app=app.name)
    return failures


def parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vps-backup", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    copying = commands.add_parser("copy", help="copy all apps, or one, to the storage")
    copying.add_argument("app", nargs="?")
    commands.add_parser("clean", help="hide copies that are no longer needed")
    return parser.parse_args(arguments)


def main(arguments: list[str]) -> int:
    chosen = parse(arguments)
    settings = Settings.read()
    storage = Restic(settings.environment, RealPrograms())
    with only_one_at_a_time():
        try:
            storage.unlock()
            if chosen.command == "clean":
                storage.clean()
                return 0
        except StorageError as error:
            report("failed", reason=str(error))
            return 1
        failures = copy(settings, storage, chosen.app)
    for failure in failures:
        report("failed", app=failure.app, part=failure.part, reason=failure.reason)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
