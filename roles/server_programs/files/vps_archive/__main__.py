"""The command vps-archive. Example: vps-archive read 2027-01-15 /tmp/day.jsonl.gz"""

import argparse
import json
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from vps_backup import locks
from vps_backup.errors import BackupError
from vps_backup.programs import RealPrograms
from vps_backup.settings import Settings
from vps_backup.storage import Restic
from vps_deploy.web import RealWeb

from vps_archive.collecting import COLLECTED, CONTAINERS, POSITION, Archive
from vps_archive.journal import Journal
from vps_archive.keeping import UPLOADED, Keeping
from vps_archive.numbers import Numbers
from vps_archive.spool import Spool

MACHINE = Path("/etc/machine-id")


def report(event: str, **details: str) -> None:
    """One line for the server's log."""
    print(json.dumps({"event": event, **details}), flush=True)


def keeping() -> Keeping:
    """Reads the key of the storage, which collecting has no right to."""
    storage = Restic(Settings.read().environment, RealPrograms())
    return Keeping(storage, MACHINE.read_text().strip())


def run_collect(_: argparse.Namespace) -> int:
    parts = (Journal(RealPrograms()), Numbers(RealWeb()), Spool())
    problems = Archive(CONTAINERS, *parts, POSITION).collect(datetime.now(UTC))
    for problem in problems:
        report("failed", reason=problem)
    return 1 if problems else 0


def run_upload(_: argparse.Namespace) -> int:
    """Not with the lock of the backups, which would wait for it. restic can do both at the
    same time."""
    with locks.only_one_at_a_time(locks.ARCHIVING):
        keeping().upload(Spool(), datetime.now(UTC), last_collected())
        UPLOADED.touch()
    report("uploaded")
    return 0


def last_collected() -> datetime:
    """Long ago if it never worked, so that nothing is removed."""
    when = COLLECTED.stat().st_mtime if COLLECTED.exists() else 0
    return datetime.fromtimestamp(when, UTC)


def run_list(_: argparse.Namespace) -> int:
    """What verify reads: when each archive was made, the oldest first."""
    for upload in sorted(keeping().uploads(), key=lambda upload: upload.time):
        report("archive", time=upload.time.isoformat(), server=upload.server)
    return 0


def run_read(chosen: argparse.Namespace) -> int:
    keeping().read(chosen.day, chosen.file)
    return 0


COMMANDS: dict[str, tuple[Callable[[argparse.Namespace], int], str]] = {
    "collect": (run_collect, "write down what is new, without uploading it"),
    "upload": (run_upload, "bring it to the storage of the backups"),
    "list": (run_list, "show every archive"),
    "read": (run_read, "write all of one day into a new file, for gzip"),
}


def parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vps-archive", description=__doc__)
    names = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        options = names.add_parser(name, help=help_text)
        if name == "read":
            options.add_argument("day", type=date.fromisoformat)
            options.add_argument("file", type=Path)
    return parser.parse_args(arguments)


def main(arguments: list[str]) -> int:
    chosen = parse(arguments)
    try:
        return COMMANDS[chosen.command][0](chosen)
    except BackupError as error:
        report("failed", reason=str(error))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
