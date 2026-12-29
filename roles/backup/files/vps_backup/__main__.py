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
from vps_backup.copying import copy_app, parts_from_before
from vps_backup.data_folder import DataFolder
from vps_backup.preparing import prepare
from vps_backup.programs import RealPrograms
from vps_backup.restoring import Restore, RestoreError, choose, shown
from vps_backup.rights import can_delete
from vps_backup.settings import App, Settings
from vps_backup.state import State
from vps_backup.storage import Copy, Restic, StorageError

LOCK = Path("/run/vps-backup.lock")
# These only look, so verify does not have to wait for a copy that takes long.
WITHOUT_LOCK = ("list", "choose", "try-delete")
WAITING = 3  # the exit code when an app is not copied until someone decides
FROM_BEFORE = (
    "there are backups of this app that this server did not make. It is not copied until "
    "you bring them back with bin/restore, or start fresh with bin/restore --start-fresh"
)
CUT_OFF = (
    "a restore of this app was cut off, so its data is incomplete. It is not copied until "
    "you run bin/restore again"
)
AS_BEFORE = "The app has the data from before the restore"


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


def chosen_apps(server: Server, chosen: argparse.Namespace) -> list[App]:
    settings = server.settings
    return [settings.app(chosen.app)] if chosen.app else settings.apps


def copy_and_remember(server: Server, app: App) -> bool:
    """Copy one app, and return whether everything of it was copied."""
    if DataFolder(app.folder).was_cut_off:
        report("failed", app=app.name, reason=CUT_OFF)
        return False
    failed = {failure.part: failure for failure in copy_app(app, server.storage)}
    for part in app.parts:
        if part not in failed:
            server.state.remember_copy(app.name, part, datetime.now(UTC))
    for failure in failed.values():
        report("failed", app=app.name, part=failure.part, reason=failure.reason)
    if not failed:
        report("copied", app=app.name)
    return not failed


def run_copy(server: Server, chosen: argparse.Namespace) -> int:
    apps = chosen_apps(server, chosen)
    server.storage.unlock()
    copies = server.storage.copies()
    waiting = [app for app in apps if parts_from_before(app, copies, server.state)]
    for app in waiting:
        report("waiting", app=app.name, reason=FROM_BEFORE)
    results = [copy_and_remember(server, app) for app in apps if app not in waiting]
    if not all(results):
        return 1
    return WAITING if waiting else 0


def run_choose(server: Server, chosen: argparse.Namespace) -> int:
    """What a restore would load, for the question that bin/restore asks first."""
    copies = server.storage.copies()
    for app in chosen_apps(server, chosen):
        for copy in choose(app, copies, chosen.at):
            print(f"{copy.app}/{copy.part}: {shown(copy.time)}")
    return 0


def restore_and_remember(server: Server, app: App, copies: list[Copy]) -> bool:
    """Restore one app, and let this server copy it from now on."""
    data, now = DataFolder(app.folder), datetime.now(UTC)
    try:
        kept = Restore(app, RealPrograms(), server.storage, data).run(copies, now)
    except (StorageError, RestoreError, OSError) as error:
        report("failed", app=app.name, reason=f"{error}. {AS_BEFORE}")
        return False
    for part in app.parts:
        server.state.remember_copy(app.name, part, now)
    report("restored", app=app.name, data_from_before=str(kept))
    return True


def run_restore(server: Server, chosen: argparse.Namespace) -> int:
    """Choose for all apps before the first one is touched."""
    copies = server.storage.copies()
    apps = [app for app in chosen_apps(server, chosen) if app.parts]
    plan = [(app, choose(app, copies, chosen.at)) for app in apps]
    results = [restore_and_remember(server, app, own) for app, own in plan]
    return 0 if all(results) else 1


def run_start_fresh(server: Server, chosen: argparse.Namespace) -> int:
    """Copy the data that is here now, although there are older copies from elsewhere."""
    app = server.settings.app(chosen.app)
    for part in app.parts:
        server.state.remember_copy(app.name, part, datetime.now(UTC))
    report("fresh", app=app.name)
    return 0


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
    "choose": (run_choose, "show which copies a restore would load"),
    "restore": (run_restore, "replace the data of all apps, or one, with copies"),
    "start-fresh": (run_start_fresh, "copy an app without restoring older copies"),
    "clean": (run_clean, "hide copies that are no longer needed"),
    "list": (run_list, "show every copy, the oldest first"),
    "try-delete": (run_try_delete, "check that this server's key cannot delete"),
}


def moment(text: str) -> datetime:
    """In the server's time zone, unless the text names another one."""
    return datetime.fromisoformat(text).astimezone()


def parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vps-backup", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        command = commands.add_parser(name, help=help_text)
        if name in ("copy", "choose", "restore"):
            command.add_argument("app", nargs="?")
        if name in ("choose", "restore"):
            command.add_argument("--at", type=moment, help='such as "2026-12-29 14:00"')
        if name == "start-fresh":
            command.add_argument("app")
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
        except (StorageError, RestoreError, KeyError) as error:
            report("failed", reason=str(error))
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
