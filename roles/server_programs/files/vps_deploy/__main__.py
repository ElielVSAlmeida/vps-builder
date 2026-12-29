"""The command vps-deploy. Example: vps-deploy rollback blog"""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from vps_backup import locks
from vps_backup.__main__ import clean_up_when_stopped
from vps_backup.commands import report
from vps_backup.errors import BackupError
from vps_backup.programs import RealPrograms

from vps_deploy import commands, settings, state
from vps_deploy.clock import RealClock
from vps_deploy.health import Health
from vps_deploy.registry import DOCKER_LOGINS, Registry, read_logins
from vps_deploy.signatures import Signatures
from vps_deploy.web import RealWeb

# Only one at a time may change versions. verify reads without waiting for it.
CHANGING = Path("/run/vps-deploy.lock")


@dataclass(frozen=True)
class Command:
    run: Callable[[commands.Server, argparse.Namespace], int]
    help_text: str
    names_app: bool = False


COMMANDS = {
    "check": Command(commands.run_check, "look for new releases, and deploy them"),
    "forget": Command(commands.run_forget, "drop releases that no app follows"),
    "prepare": Command(
        commands.run_prepare, "choose the first version", names_app=True
    ),
    "confirm": Command(
        commands.run_confirm, "note that the first version works", names_app=True
    ),
    "rollback": Command(
        commands.run_rollback, "go back to the release before", names_app=True
    ),
    "clean": Command(commands.run_clean, "remove images that nothing needs"),
    "list": Command(commands.run_list, "show which version runs"),
}


def parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vps-deploy", description=__doc__)
    names = parser.add_subparsers(dest="command", required=True)
    for name, command in COMMANDS.items():
        options = names.add_parser(name, help=command.help_text)
        if command.names_app:
            options.add_argument("app")
        if name == "rollback":
            options.add_argument("version", nargs="?", help="of an A/B test, such as b")
    return parser.parse_args(arguments)


def this_server() -> commands.Server:
    programs, web, clock = RealPrograms(), RealWeb(), RealClock()
    return commands.Server(
        settings.read_apps(settings.FILE),
        state.State(state.FILE),
        Registry(web, read_logins(DOCKER_LOGINS)),
        Signatures(programs),
        programs,
        Health(web, programs, clock),
        clock,
        partial(locks.only_one_at_a_time, locks.WRITING),
    )


def main(arguments: list[str]) -> int:
    chosen = parse(arguments)
    clean_up_when_stopped()
    command = COMMANDS[chosen.command]
    if chosen.command == "list":
        return command.run(this_server(), chosen)
    with locks.only_one_at_a_time(CHANGING):
        try:
            return command.run(this_server(), chosen)
        except BackupError as error:
            report("failed", reason=str(error))
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
