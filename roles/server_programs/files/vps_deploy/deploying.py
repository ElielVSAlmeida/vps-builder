"""Replaces the version of an app that runs, and takes a bad one back (P4, P5)."""

from vps_backup.commands import report
from vps_backup.containers import Containers
from vps_backup.data_folder import DataFolder
from vps_backup.errors import BackupError
from vps_backup.programs import Programs

from vps_deploy.errors import DeployError
from vps_deploy.files import write_in_one_step
from vps_deploy.health import Health
from vps_deploy.settings import App
from vps_deploy.signatures import Release
from vps_deploy.state import State
from vps_deploy.track import Track


def refuse_unfinished(app: App, releases: dict[str, Release]) -> None:
    """Docker Compose needs an image for every version, also to start only one of them."""
    missing = [tag for tag in app.tags if tag not in releases]
    if missing:
        raise DeployError(
            f"{app.name} has no release of {', '.join(missing)} yet. "
            "Publish one, and run bin/apply again"
        )


def write_versions(app: App, releases: dict[str, Release]) -> None:
    """Docker Compose fills these into compose.yml."""
    refuse_unfinished(app, releases)
    lines = [
        f"IMAGE_{version.service.upper().replace('-', '_')}="
        f"{app.image}@{releases[version.tag].digest}\n"
        for version in app.versions
    ]
    write_in_one_step(app.folder / ".env", "".join(lines))


def current_versions(app: App, state: State) -> dict[str, Release]:
    """What runs for each tag, as far as it has a release."""
    found = {tag: state.track(app, tag).current for tag in app.tags}
    return {tag: release for tag, release in found.items() if release}


class Deploy:
    """Example: Deploy(app, "release", state, RealPrograms(), health).run(release)

    A power cut leaves "starting" in the state. It is only cleared once it is certain
    which version runs, so recover() finds every deploy that was cut off.
    """

    def __init__(
        self, app: App, tag: str, state: State, programs: Programs, health: Health
    ) -> None:
        self._app = app
        self._tag = tag
        self._state = state
        compose = ["docker", "compose", "--file", str(app.folder / "compose.yml")]
        self._containers = Containers(compose, programs)
        self._health = health

    def run(self, release: Release) -> None:
        """Start a release and wait until it works, or bring back the one from before."""
        if DataFolder(self._app.folder).was_cut_off:
            raise DeployError(
                "a restore of this app was cut off, so run bin/restore again first"
            )
        self._save(self._track.begin(release))
        try:
            self._start(release)
        except BackupError as error:
            self._keep_log()
            problem = f"{error}{self._start_current()}"
            self._save(self._track.fail(problem))
            raise DeployError(problem) from error
        self._save(self._track.succeed())

    def recover(self) -> None:
        """After something stopped a deploy halfway: back to the last one that works.

        Always ends with an error, because the owner should hear about it.
        """
        cut_off = self._track.starting
        assert cut_off is not None
        problem = self._start_current()
        self._save(self._track.cut_off())
        raise DeployError(
            f"the deploy of commit {cut_off.commit} was cut off, so it was undone{problem}"
        )

    @property
    def _track(self) -> Track:
        return self._state.track(self._app, self._tag)

    def _save(self, track: Track) -> None:
        self._state.save(self._app, self._tag, track)

    def _start(self, release: Release) -> None:
        others = current_versions(self._app, self._state)
        write_versions(self._app, {**others, self._tag: release})
        services = self._app.services(self._tag)
        self._containers.do("up", "--detach", "--no-deps", *services)
        self._health.wait(self._app, self._tag)

    def _start_current(self) -> str:
        """Returns what went wrong, to be added to the first problem."""
        current = self._track.current
        assert current is not None, "prepare() comes before every deploy"
        try:
            self._start(current)
        except BackupError as error:
            return f". And the version from before does not answer either: {error}"
        return ""

    def _keep_log(self) -> None:
        """The new containers are about to disappear, and what they said with them."""
        services = self._app.services(self._tag)
        try:
            lines = self._containers.do("logs", "--no-color", "--tail", "15", *services)
        except BackupError as error:
            lines = str(error)
        report("log", app=self._app.name, tag=self._tag, lines=lines)
