"""The command vps-backup. Example: vps-backup copy blog"""

import argparse
import fcntl
import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from vps_backup import state as memory
from vps_backup.copying import copy_app
from vps_backup.preparing import prepare
from vps_backup.programs import RealPrograms
from vps_backup.rights import can_delete
from vps_backup.settings import Settings
from vps_backup.state import State
from vps_backup.storage import Restic, StorageError

LOCK = Path("/run/vps-backup.lock")
# These only look, so verify does not have to wait for a copy that takes long.
WITHOUT_LOCK = ("list", "try-delete")


@dataclass(frozen=True)
class Server:
    """Everything a command needs."""

    settings: Settings
    storage: Restic
    state: State


@contextmanager
def only_one_at_a_time() -> Iterator[None]:
    """Wait until no other vps-backup runs. The lock ends with the program, even a killed one."""
    with LOCK.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def report(event: str, **details: str) -> None:
    """One line for the server's log."""
    print(json.dumps({"event": event, **details}), flush=True)


def run_prepare(server: Server, _: argparse.Namespace) -> int:
    address = server.settings.environment["RESTIC_REPOSITORY"]
    is_new = prepare(server.storage, server.state, address)
    report("created" if is_new else "ready")
    return 0


def run_copy(server: Server, chosen: argparse.Namespace) -> int:
    settings, storage = server.settings, server.storage
    apps = [settings.app(chosen.app)] if chosen.app else settings.apps
    storage.unlock()
    failures = []
    for app in apps:
        failed = {failure.part: failure for failure in copy_app(app, storage)}
        for part in app.parts:
            if part not in failed:
                server.state.remember_copy(app.name, part, datetime.now(UTC))
        report("incomplete" if failed else "copied", app=app.name)
        failures += failed.values()
    for failure in failures:
        report("failed", app=failure.app, part=failure.part, reason=failure.reason)
    return 1 if failures else 0


def run_clean(server: Server, _: argparse.Namespace) -> int:
    server.storage.unlock()
    server.storage.clean()
    report("cleaned")
    return 0


def run_list(server: Server, _: argparse.Namespace) -> int:
    """What verify reads. "first" is when this server started to copy the part."""
    for copy in sorted(server.storage.copies(), key=lambda copy: copy.time):
        first = server.state.first_copy(copy.app, copy.part)
        times = {"time": copy.time.isoformat(), "first": first and first.isoformat()}
        print(json.dumps({"app": copy.app, "part": copy.part, **times}))
    return 0


def run_try_delete(server: Server, _: argparse.Namespace) -> int:
    possible = can_delete(server.settings.environment, RealPrograms())
    report("deleted" if possible else "refused")
    return 0


COMMANDS: dict[str, tuple[Callable[[Server, argparse.Namespace], int], str]] = {
    "prepare": (run_prepare, "get the storage ready, once"),
    "copy": (run_copy, "copy all apps, or one, to the storage"),
    "clean": (run_clean, "hide copies that are no longer needed"),
    "list": (run_list, "show every copy, the oldest first"),
    "try-delete": (run_try_delete, "check that this server's key cannot delete"),
}


def parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vps-backup", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        command = commands.add_parser(name, help=help_text)
        if name == "copy":
            command.add_argument("app", nargs="?")
    return parser.parse_args(arguments)


def main(arguments: list[str]) -> int:
    chosen = parse(arguments)
    settings = Settings.read()
    storage = Restic(settings.environment, RealPrograms())
    run, _ = COMMANDS[chosen.command]
    looks = chosen.command in WITHOUT_LOCK
    with nullcontext() if looks else only_one_at_a_time():
        try:
            return run(Server(settings, storage, State(memory.FILE)), chosen)
        except (StorageError, KeyError) as error:
            report("failed", reason=str(error))
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
