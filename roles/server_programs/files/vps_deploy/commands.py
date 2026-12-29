"""What each command of vps-deploy does. They return the exit code."""

import argparse
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from vps_backup.commands import report
from vps_backup.errors import BackupError
from vps_backup.programs import Programs

from vps_deploy.clock import Clock
from vps_deploy.deploying import (
    Deploy,
    current_versions,
    refuse_unfinished,
    write_versions,
)
from vps_deploy.errors import DeployError
from vps_deploy.health import Health
from vps_deploy.registry import Registry, TooManyRequests
from vps_deploy.settings import App
from vps_deploy.signatures import Release, Signatures
from vps_deploy.state import State

# bin/apply writes it, so that no deploy starts while it changes the same containers. It
# counts for a while only, because a run that is interrupted does not remove it.
PAUSE = Path("/run/vps-deploy.pause")
PAUSE_COUNTS_FOR = timedelta(minutes=30)
TRY_AGAIN_AFTER = timedelta(minutes=10)
DOWNLOAD_LIMIT = "10m"
BACKUP_LIMIT = "15m"


@dataclass(frozen=True)
class Server:
    """Everything a command needs, so that tests can bring their own."""

    apps: list[App]
    state: State
    registry: Registry
    signatures: Signatures
    programs: Programs
    health: Health
    clock: Clock
    # Keeps a copy or restore from changing the same app at the same time.
    while_writing: Callable[[], AbstractContextManager[None]]
    pause: Path = PAUSE

    def app(self, name: str) -> App:
        for app in self.apps:
            if app.name == name:
                return app
        known = ", ".join(app.name for app in self.apps) or "none"
        raise DeployError(f"there is no app {name!r} with releases, only: {known}")

    def deploy(self, app: App, tag: str) -> Deploy:
        return Deploy(app, tag, self.state, self.programs, self.health)


def is_paused(file: Path, now: datetime) -> bool:
    if not file.exists():
        return False
    since = datetime.fromtimestamp(file.stat().st_mtime, now.tzinfo)
    return now - since < PAUSE_COUNTS_FOR


def run_program(server: Server, limit: str, command: list[str], what: str) -> None:
    """Run something that may hang, and stop the deploy if it fails."""
    answer = server.programs.run(["timeout", limit, *command], {})
    if answer.returncode == 0:
        return
    said = (answer.stderr or answer.stdout).strip().splitlines()[-1:]
    raise DeployError(f"{what} failed: {' '.join(said) or answer.returncode}")


def download(server: Server, app: App, release: Release) -> None:
    image = f"{app.image}@{release.digest}"
    command = ["docker", "pull", "--quiet", image]
    run_program(server, DOWNLOAD_LIMIT, command, "the download")


def newer_release(
    server: Server, app: App, tag: str, digest: str, or_last: bool = False
) -> Release:
    """The signed release behind a digest, unless it is an old one (C5).

    Example: newer_release(server, app, "release", digest, or_last=True)
    """
    release = server.signatures.newest(app, tag, digest)
    last = server.state.track(app, tag).last_number
    if release.number < last or (release.number == last and not or_last):
        raise DeployError(
            f"release {release.number} is not newer than {last}, which already ran"
        )
    return release


def deploy_new(server: Server, app: App, tag: str, digest: str) -> None:
    release = newer_release(server, app, tag, digest)
    download(server, app, release)
    backup = ["vps-backup", "copy", app.name]
    run_program(server, BACKUP_LIMIT, backup, "the backup before the deploy")
    with server.while_writing():
        server.deploy(app, tag).run(release)
    now = server.clock.now().isoformat()
    details = {"commit": release.commit, "digest": release.digest, "time": now}
    report("deployed", app=app.name, tag=tag, **details)


def ask_registry(server: Server, app: App, tag: str) -> str | None:
    """The digest behind the tag, or None while the registry wants to be left alone."""
    host, now = app.image.split("/")[0], server.clock.now()
    if not server.state.may_ask(host, now):
        return None
    try:
        digest = server.registry.digest(app.image, tag)
    except TooManyRequests as error:
        server.state.wait_longer(host, now, error.wait)
        raise
    server.state.answered(host)
    server.state.save(app, tag, server.state.track(app, tag).answered(digest, now))
    return digest


def note_problem(server: Server, app: App, tag: str, problem: str) -> bool:
    """Report it once, and not every minute. Returns whether it was new."""
    track = server.state.track(app, tag)
    server.state.save(app, tag, replace(track, problem=problem))
    if problem == track.problem:
        return False
    report("failed", app=app.name, tag=tag, reason=problem)
    return True


def check_tag(server: Server, app: App, tag: str) -> None:
    """Look for a new release of one app and tag, and deploy it."""
    cut_off = server.state.track(app, tag).starting
    if cut_off:
        put_off(server, app, tag, cut_off.digest)
        with server.while_writing():
            server.deploy(app, tag).recover()
    refuse_unfinished(app, current_versions(app, server.state))
    digest, now = ask_registry(server, app, tag), server.clock.now()
    if digest is None or server.state.track(app, tag).needs_no_look(digest, now):
        return
    put_off(server, app, tag, digest)
    deploy_new(server, app, tag, digest)


def put_off(server: Server, app: App, tag: str, digest: str) -> None:
    """If this digest fails, whatever the reason, it is not tried again every minute."""
    later = server.clock.now() + TRY_AGAIN_AFTER
    track = server.state.track(app, tag)
    server.state.save(app, tag, replace(track, judged=digest, ask_after=later))


def run_check(server: Server, _: argparse.Namespace) -> int:
    """What the timer does every minute. One app's problem does not stop the others."""
    if is_paused(server.pause, server.clock.now()):
        return 0
    new_problems = 0
    for app, tag in [(app, tag) for app in server.apps for tag in app.tags]:
        try:
            check_tag(server, app, tag)
        except (BackupError, OSError) as error:
            new_problems += note_problem(server, app, tag, str(error))
        except (
            Exception
        ) as error:  # a mistake in this program, which others survive too
            said = f"{type(error).__name__}: {error}"
            new_problems += note_problem(server, app, tag, said)
    return 1 if new_problems else 0


def prepare_tag(server: Server, app: App, tag: str) -> bool:
    """Make sure that there is a version to start. Returns whether it is another one."""
    starting = server.state.track(app, tag).starting
    if starting:
        put_off(server, app, tag, starting.digest)
        server.state.save(app, tag, server.state.track(app, tag).cut_off())
    track = server.state.track(app, tag)
    if track.is_proven:
        return False
    digest = server.registry.digest(app.image, tag)
    release = newer_release(server, app, tag, digest, or_last=True)
    download(server, app, release)
    server.state.save(app, tag, track.choose(release))
    return release != track.current


def run_prepare(server: Server, chosen: argparse.Namespace) -> int:
    """For bin/apply, which starts the app itself. Never changes a version that works (P4)."""
    app = server.app(chosen.app)
    created = [tag for tag in app.tags if prepare_tag(server, app, tag)]
    write_versions(app, current_versions(app, server.state))
    report("created" if created else "ready", app=app.name, tags=", ".join(created))
    return 0


def run_confirm(server: Server, chosen: argparse.Namespace) -> int:
    """For bin/apply, which saw the app answer. Until then prepare may choose again."""
    app = server.app(chosen.app)
    for tag in app.tags:
        server.state.save(app, tag, server.state.track(app, tag).confirm())
    return 0


def run_forget(server: Server, _: argparse.Namespace) -> int:
    """For bin/apply, after it wrote which releases the apps follow now."""
    forgotten = server.state.forget_others(server.apps)
    report("forgot" if forgotten else "ready", releases=", ".join(forgotten))
    return 0


def run_rollback(server: Server, chosen: argparse.Namespace) -> int:
    """Back to the release before this one, until there is a newer one (P5)."""
    app = server.app(chosen.app)
    name = chosen.version or app.versions[0].name
    tags = {version.name: version.tag for version in app.versions}
    if name not in tags:
        raise DeployError(f"{app.name} has no version {name!r}")
    refuse_unfinished(app, current_versions(app, server.state))
    try:
        release = server.state.track(app, tags[name]).older()
    except DeployError as error:
        raise DeployError(f"{app.name}: {error}") from error
    with server.while_writing():
        server.deploy(app, tags[name]).run(release)
    details = {"commit": release.commit, "digest": release.digest}
    report("rolled back", app=app.name, tag=tags[name], **details)
    return 0


def run_list(server: Server, _: argparse.Namespace) -> int:
    """What verify reads: which version runs, and whether something is wrong."""
    for app, tag in [(app, tag) for app in server.apps for tag in app.tags]:
        track = server.state.track(app, tag)
        now = track.current
        shown = {
            "app": app.name,
            "tag": tag,
            "services": app.services(tag),
            "image": now and f"{app.image}@{now.digest}",
            "commit": now and now.commit,
            "checked": track.checked and track.checked.isoformat(),
            "problem": track.problem,
        }
        print(json.dumps(shown))
    return 0


def unused(shown: str, used: set[str], kept: set[str]) -> list[str]:
    """Which images can go. Example: unused(docker_image_ls, {"sha256:4f.."}, kept)"""
    found = []
    for image in map(json.loads, shown.splitlines()):
        by_digest = f"{image['Repository']}@{image['Digest']}"
        if image["ID"] in used or by_digest in kept:
            continue
        if image["Repository"] == "<none>":
            found.append(image["ID"])
        elif image["Tag"] == "<none>":
            found.append(by_digest)
        else:
            found.append(f"{image['Repository']}:{image['Tag']}")
    return found


def run_clean(server: Server, _: argparse.Namespace) -> int:
    """Remove images that no container uses, except the releases for going back (R4)."""
    listing = ["docker", "image", "ls", "--digests", "--no-trunc", "--format", "json"]
    images = server.programs.run(listing, {}).stdout
    containers = server.programs.run(["docker", "ps", "--all", "--quiet"], {}).stdout
    details = ["docker", "inspect", "--format", "{{.Image}}", *containers.split()]
    used = server.programs.run(details, {}).stdout.split() if containers else []
    removed = unused(images, set(used), server.state.kept_images(server.apps))
    for image in removed:
        server.programs.run(["docker", "image", "rm", image], {})
    report("cleaned", images=str(len(removed)))
    return 0
