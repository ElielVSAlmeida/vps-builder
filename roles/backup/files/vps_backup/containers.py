"""The containers of one app, or those of its rehearsal."""

from vps_backup.errors import BackupError
from vps_backup.programs import Programs
from vps_backup.settings import Database


class DockerError(BackupError):
    """Docker or a command in a container failed. Says what it said."""


class Containers:
    """Example: Containers(app.compose, RealPrograms()).do("stop")"""

    def __init__(self, compose: list[str], programs: Programs) -> None:
        self._compose = compose
        self._programs = programs

    def do(self, *words: str) -> str:
        """Run docker compose, and return what it printed."""
        answer = self._programs.run([*self._compose, *words], {})
        if answer.returncode != 0:
            said = " / ".join(answer.stderr.strip().splitlines()[-3:])
            raise DockerError(f"docker compose {words[0]} failed: {said}")
        return answer.stdout

    def try_to(self, *words: str) -> None:
        """The same after an earlier failure, which is the one to report."""
        self._programs.run([*self._compose, *words], {})

    def start(self, *names: str) -> None:
        """Start some of them, or all, and wait until they are ready."""
        self.do("up", "--detach", "--wait", *names)

    def loader(self, database: Database) -> list[str]:
        """Get an empty database ready, and return the command that takes a copy."""
        if database.load_while == "stopped":
            alone = ["run", "--rm", "--no-deps", "--no-TTY", "--interactive"]
            return [*self._compose, *alone, database.name, *database.load]
        self.start(database.name)
        inside = ["exec", "--no-TTY", database.name]
        return [*self._compose, *inside, *database.load]

    def contents(self, database: Database) -> int:
        """How much is in a database that runs. 0 means empty."""
        inside = ["exec", "--no-TTY", database.name]
        shown = self.do(*inside, *database.contents).strip()
        if not shown.isdecimal():
            raise DockerError(
                f"counting what is in {database.name} gave {shown!r}, expected a number"
            )
        return int(shown)
