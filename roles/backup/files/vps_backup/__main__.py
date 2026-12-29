"""The command vps-backup. Example: vps-backup copy blog"""

import argparse
import signal
import sys
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from types import FrameType

from vps_backup import commands, locks, state
from vps_backup.errors import BackupError
from vps_backup.programs import RealPrograms
from vps_backup.settings import Settings
from vps_backup.storage import Restic


@dataclass(frozen=True)
class Command:
    run: Callable[[commands.Server, argparse.Namespace], int]
    help_text: str
    # None if it only looks, so that verify does not wait for a copy that takes long.
    lock: Path | None = locks.WRITING


COMMANDS = {
    "prepare": Command(commands.run_prepare, "get the storage ready, once"),
    "copy": Command(commands.run_copy, "copy all apps, or one, to the storage"),
    "choose": Command(commands.run_choose, "show what a restore would load", None),
    "restore": Command(commands.run_restore, "replace the data of apps with copies"),
    "start-fresh": Command(commands.run_start_fresh, "do not restore older copies"),
    "rehearse": Command(
        commands.run_rehearse, "try the newest copies", locks.REHEARSING
    ),
    "clean": Command(commands.run_clean, "hide copies that are no longer needed"),
    "list": Command(commands.run_list, "show every copy, the oldest first", None),
    "rehearsals": Command(commands.run_rehearsals, "show how they went", None),
    "try-delete": Command(commands.run_try_delete, "test this server's key", None),
}


def moment(text: str) -> datetime:
    """In the server's time zone, unless the text names another one."""
    return datetime.fromisoformat(text).astimezone()


def parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vps-backup", description=__doc__)
    names = parser.add_subparsers(dest="command", required=True)
    for name, command in COMMANDS.items():
        options = names.add_parser(name, help=command.help_text)
        if name in ("copy", "choose", "restore", "rehearse"):
            options.add_argument("app", nargs="?")
        if name in ("choose", "restore"):
            options.add_argument("--at", type=moment, help='such as "2026-12-29 14:00"')
        if name == "start-fresh":
            options.add_argument("app")
    return parser.parse_args(arguments)


def stop(number: int, _: FrameType | None) -> None:
    raise SystemExit(128 + number)


def clean_up_when_stopped() -> None:
    """systemd ends a run that takes too long, and Python would not clean up then."""
    signal.signal(signal.SIGTERM, stop)


def main(arguments: list[str]) -> int:
    chosen = parse(arguments)
    clean_up_when_stopped()
    settings, programs = Settings.read(), RealPrograms()
    server = commands.Server(
        settings,
        Restic(settings.environment, programs),
        state.State(state.FILE),
        programs,
        partial(locks.only_one_at_a_time, locks.WRITING),
    )
    command = COMMANDS[chosen.command]
    with locks.only_one_at_a_time(command.lock) if command.lock else nullcontext():
        try:
            return command.run(server, chosen)
        except (BackupError, KeyError) as error:
            commands.report("failed", reason=str(error))
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
