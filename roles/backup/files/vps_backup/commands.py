"""What each command of vps-backup does. They return the exit code."""

import argparse
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from vps_backup.copying import copy_app, parts_from_before
from vps_backup.data_folder import DataFolder
from vps_backup.errors import BackupError
from vps_backup.preparing import prepare
from vps_backup.programs import Programs
from vps_backup.rehearsal import Rehearsal
from vps_backup.restoring import Restore, choose, missing, shown
from vps_backup.rights import can_delete
from vps_backup.settings import App, Settings
from vps_backup.state import State
from vps_backup.storage import Copy, Restic

REHEARSAL_FOLDER = Path("/var/lib/vps-backup/rehearsal")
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
    programs: Programs
    while_writing: Callable[[], AbstractContextManager[None]]


def report(event: str, **details: str) -> None:
    """One line for the server's log."""
    print(json.dumps({"event": event, **details}), flush=True)


def run_prepare(server: Server, _: argparse.Namespace) -> int:
    address = server.settings.environment["RESTIC_REPOSITORY"]
    is_new = prepare(server.storage, server.state, address)
    never = [
        f"{app.name}/{part}"
        for app in server.settings.apps
        for part in app.parts
        if not server.state.last_copy(app.name, part)
    ]
    report("created" if is_new else "ready", never_copied=", ".join(never))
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


def plan_restore(
    server: Server, chosen: argparse.Namespace
) -> list[tuple[App, list[Copy]]]:
    """What to load for each app. One without copies gets none, unless no app has any."""
    copies = server.storage.copies()
    plan, refused = [], None
    for app in (app for app in chosen_apps(server, chosen) if app.parts):
        try:
            plan.append((app, choose(app, copies, chosen.at)))
        except BackupError as error:
            refused = refused or error
            plan.append((app, []))
    if refused and not any(own for _, own in plan):
        raise refused
    return plan


def run_choose(server: Server, chosen: argparse.Namespace) -> int:
    """What a restore would do, for the question that bin/restore asks first."""
    for app, copies in plan_restore(server, chosen):
        for copy in copies:
            print(f"{copy.app}/{copy.part}: {shown(copy.time)}")
        if not copies:
            print(f"{app.name}: no copy, so it stays as it is")
            continue
        for part in missing(app, copies):
            print(f"{app.name}/{part}: NO COPY, so it will be empty")
    return 0


def restore_and_remember(server: Server, app: App, copies: list[Copy]) -> bool:
    """Restore one app, and let this server copy it from now on."""
    data, now = DataFolder(app.folder), datetime.now(UTC)
    try:
        kept = Restore(app, server.programs, server.storage, data).run(copies, now)
    except (BackupError, OSError) as error:
        result = CUT_OFF if data.was_cut_off else AS_BEFORE
        report("failed", app=app.name, reason=f"{error}. {result}")
        return False
    for part in app.parts:
        server.state.remember_start(app.name, part, now)
    report("restored", app=app.name, data_from_before=str(kept))
    return True


def run_restore(server: Server, chosen: argparse.Namespace) -> int:
    """Choose for all apps before the first one is touched."""
    plan = plan_restore(server, chosen)
    results = [restore_and_remember(server, app, own) for app, own in plan if own]
    return 0 if all(results) else 1


def run_start_fresh(server: Server, chosen: argparse.Namespace) -> int:
    """Copy the data that is here now, although there are older copies from elsewhere."""
    app = server.settings.app(chosen.app)
    for part in app.parts:
        server.state.remember_start(app.name, part, datetime.now(UTC))
    report("fresh", app=app.name)
    return 0


def find_problems(server: Server, app: App) -> list[str]:
    """Try the newest copy of every part of an app, one after the other."""
    place = (app.folder, REHEARSAL_FOLDER)
    rehearsal = Rehearsal(app, server.programs, server.storage, *place)
    try:
        copies = choose(app, server.storage.copies(), None)
    except BackupError as error:
        return [str(error)]
    problems = [f"there is no copy of {app.name}/{p}" for p in missing(app, copies)]
    for copy in copies:
        try:
            rehearsal.run(copy)
        except (BackupError, OSError) as error:
            problems.append(str(error))
    return problems


def run_rehearse(server: Server, chosen: argparse.Namespace) -> int:
    """Prove that every app can be restored (B5). Copies go on being made meanwhile."""
    passed = True
    for app in (app for app in chosen_apps(server, chosen) if app.parts):
        problem = "; ".join(find_problems(server, app)) or None
        with server.while_writing():
            server.state.remember_rehearsal(app.name, datetime.now(UTC), problem)
        report("rehearsed", app=app.name, problem=problem or "none")
        passed = passed and not problem
    return 0 if passed else 1


def run_clean(server: Server, _: argparse.Namespace) -> int:
    server.storage.unlock()
    server.storage.clean()
    report("cleaned")
    return 0


def run_list(server: Server, _: argparse.Namespace) -> int:
    """What verify reads: every copy, and what this server remembers about its part.

    "first" is when it started to copy the part, "last" its last complete copy.
    """
    for copy in sorted(server.storage.copies(), key=lambda copy: copy.time):
        first = server.state.first_copy(copy.app, copy.part)
        last = server.state.last_copy(copy.app, copy.part)
        times = {"time": copy.time, "first": first, "last": last}
        shown_times = {name: time and time.isoformat() for name, time in times.items()}
        print(json.dumps({"app": copy.app, "part": copy.part, **shown_times}))
    return 0


def run_rehearsals(server: Server, _: argparse.Namespace) -> int:
    """What verify reads: when each app was last tried, and what was wrong."""
    for app in server.settings.apps:
        time, problem = server.state.rehearsal(app.name) or (None, None)
        shown_time = time and time.isoformat()
        print(json.dumps({"app": app.name, "time": shown_time, "problem": problem}))
    return 0


def run_try_delete(server: Server, _: argparse.Namespace) -> int:
    possible = can_delete(server.settings.environment, server.programs)
    report("deleted" if possible else "refused")
    return 0
