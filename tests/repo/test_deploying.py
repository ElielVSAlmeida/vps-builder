"""P4 to P7: a bad release takes itself back, and a restart in the middle does no harm."""

import argparse
import json
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path

import pytest
from fake_docker import FakeClock, FakeDocker
from vps_deploy import commands
from vps_deploy.errors import DeployError
from vps_deploy.health import Health
from vps_deploy.registry import RegistryError, TooManyRequests
from vps_deploy.settings import App
from vps_deploy.signatures import Release, SignatureError
from vps_deploy.state import State

IMAGE = "ghcr.io/example/blog"
NOTHING = argparse.Namespace()
BLOG = argparse.Namespace(app="blog", version=None)


def release(number: int) -> Release:
    return Release(f"sha256:{number:064x}", number, f"commit{number}")


class FakeRegistry:
    """What each tag points to. An error in place of a release is raised."""

    def __init__(self) -> None:
        self.tags: dict[str, Release | DeployError] = {}
        self.questions = 0

    def digest(self, image: str, tag: str) -> str:
        self.questions += 1
        found = self.tags[tag]
        if isinstance(found, DeployError):
            raise found
        return found.digest


class FakeSignatures:
    """Knows who signed what. Example: FakeSignatures(registry).unsigned.add(digest)"""

    def __init__(self, registry: FakeRegistry) -> None:
        self._registry = registry
        self.unsigned: set[str] = set()
        self.checks = 0

    def newest(self, app: App, tag: str, digest: str) -> Release:
        self.checks += 1
        if digest in self.unsigned:
            raise SignatureError(f"{app.name}: no signatures found")
        return next(r for r in self._registry.tags.values() if r.digest == digest)


class Bench:
    """A server with the app "blog" on release 1. Example: Bench(tmp_path).check()"""

    def __init__(
        self, folder: Path, *versions: tuple[str, str, str], confirmed: bool = True
    ) -> None:
        values = [
            {"name": name, "service": service, "tag": tag}
            for name, service, tag in versions or [("", "web", "release")]
        ]
        self.app = App.parse(
            {
                "name": "blog",
                "image": IMAGE,
                "key_file": "blog.pub",
                "signed_for": "blog",
                "versions": values,
                "workers": ["mailer"],
                "port": 8080,
                "health": "/healthz",
                "domain": "blog.example.com",
            }
        )
        self.app.folder.mkdir(parents=True)
        self.docker, self.clock = FakeDocker(self.app), FakeClock()
        self.registry = FakeRegistry()
        self.signatures = FakeSignatures(self.registry)
        self.state = State(folder / "state.json")
        self.pause = folder / "pause"
        for tag in self.app.tags:
            self.registry.tags[tag] = release(1)
        assert self.prepare() == 0
        if confirmed:
            assert commands.run_confirm(self.server, BLOG) == 0
        services = [version.service for version in self.app.versions]
        self.docker.running = dict.fromkeys([*services, "mailer"], release(1).digest)
        self.docker.commands.clear()

    @property
    def server(self) -> commands.Server:
        return commands.Server(
            [self.app],
            self.state,
            self.registry,
            self.signatures,
            self.docker,
            Health(self.docker, self.docker, self.clock),
            self.clock,
            nullcontext,
            self.pause,
        )

    def prepare(self) -> int:
        return commands.run_prepare(self.server, BLOG)

    def check(self) -> int:
        return commands.run_check(self.server, NOTHING)

    def publish(self, number: int, tag: str = "release") -> None:
        self.registry.tags[tag] = release(number)

    def runs(self, service: str = "web") -> int:
        return int(self.docker.running[service].removeprefix("sha256:"), 16)

    def track(self, tag: str = "release"):  # noqa: ANN201
        return self.state.track(self.app, tag)

    def did(self, *words: str) -> list[int]:
        """Where in the list of commands these words appear."""
        return [
            place
            for place, command in enumerate(self.docker.commands)
            if set(words) <= set(command)
        ]


@pytest.fixture
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bench:
    monkeypatch.setattr("vps_deploy.settings.APPS", tmp_path / "apps")
    return Bench(tmp_path)


@pytest.fixture
def ab_bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bench:
    monkeypatch.setattr("vps_deploy.settings.APPS", tmp_path / "apps")
    return Bench(tmp_path, ("a", "web", "release"), ("b", "web-b", "release-b"))


def printed(capsys: pytest.CaptureFixture[str]) -> list[dict[str, str]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_P2_nothing_happens_without_a_new_release(bench: Bench) -> None:
    assert bench.check() == 0
    assert bench.docker.commands == []
    assert bench.signatures.checks == 1, "only when the app was prepared"


def test_P2_P6_a_new_release_is_downloaded_and_backed_up_before_it_runs(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.publish(2)
    assert bench.check() == 0
    assert (bench.runs(), bench.runs("mailer")) == (2, 2)
    [download], [backup] = bench.did("pull"), bench.did("vps-backup", "copy", "blog")
    [start] = bench.did("up")
    assert download < backup < start
    line = printed(capsys)[-1]
    assert (line["event"], line["app"], line["commit"]) == (
        "deployed",
        "blog",
        "commit2",
    )
    assert line["digest"] == release(2).digest


def test_P4_an_unhealthy_release_is_replaced_and_never_tried_again(
    bench: Bench,
) -> None:
    bench.docker.broken.add(release(2).digest)
    bench.publish(2)
    began = bench.clock.now()
    assert bench.check() == 1
    assert bench.runs() == 1
    assert bench.clock.now() - began < timedelta(minutes=2)
    bench.docker.commands.clear()
    for _ in range(3):
        bench.clock.sleep(700)
        bench.check()
    assert not bench.did("up")
    bench.publish(3)
    assert bench.check() == 0
    assert bench.runs() == 3


def test_P4_its_last_log_lines_are_saved_before_its_container_is_gone(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.docker.broken.add(release(2).digest)
    bench.publish(2)
    bench.check()
    [log], [_, back] = bench.did("logs"), bench.did("up")
    assert log < back
    assert "log" in [line["event"] for line in printed(capsys)]


def test_P4_a_worker_that_keeps_crashing_counts_too(bench: Bench) -> None:
    bench.docker.crashing_workers.add(release(2).digest)
    bench.publish(2)
    assert bench.check() == 1
    assert bench.runs("mailer") == 1
    assert "mailer" in bench.track().problem


def test_P4_nothing_loops_when_the_old_version_does_not_come_back_either(
    bench: Bench,
) -> None:
    bench.docker.broken |= {release(1).digest, release(2).digest}
    bench.publish(2)
    assert bench.check() == 1
    assert "the version from before does not answer either" in bench.track().problem
    bench.docker.commands.clear()
    bench.check()
    assert not bench.did("up")


@pytest.mark.parametrize("cause", ["pull", "vps-backup copy"])
def test_P6_without_an_image_or_a_backup_nothing_changes(
    bench: Bench, cause: str
) -> None:
    bench.docker.failing[cause] = "no space left"
    bench.publish(2)
    assert bench.check() == 1
    assert not bench.did("up")
    tries = len(bench.docker.commands)
    bench.clock.sleep(60)
    assert bench.check() == 0
    assert len(bench.docker.commands) == tries, "not every minute"
    bench.docker.failing.clear()
    bench.clock.sleep(600)
    assert bench.check() == 0
    assert bench.runs() == 2


def test_P6_an_app_whose_restore_was_cut_off_is_left_alone(bench: Bench) -> None:
    (bench.app.folder / "data-being-replaced").mkdir()
    bench.publish(2)
    assert bench.check() == 1
    assert not bench.did("up")


def test_C5_unsigned_and_older_releases_never_run(bench: Bench) -> None:
    bench.publish(3)
    bench.check()
    bench.publish(2)
    assert bench.check() == 1
    assert "not newer" in bench.track().problem
    bench.publish(4)
    bench.signatures.unsigned.add(release(4).digest)
    assert bench.check() == 1
    assert bench.runs() == 3


def test_P2_a_registry_that_is_away_changes_nothing(bench: Bench) -> None:
    bench.registry.tags["release"] = RegistryError("ghcr.io did not answer")
    assert bench.check() == 1
    assert bench.runs() == 1
    checked = bench.track().checked
    bench.clock.sleep(60)
    assert bench.check() == 0, "it is reported once"
    assert bench.track().checked == checked
    assert "did not answer" in bench.track().problem
    bench.publish(1)
    bench.check()
    assert bench.track().problem is None, "verify must not name an old problem"


def test_P2_a_registry_that_wants_fewer_questions_gets_them(bench: Bench) -> None:
    limit = TooManyRequests(IMAGE, None)
    bench.registry.tags["release"] = limit
    before = bench.registry.questions
    for _ in range(30):
        bench.check()
        bench.clock.sleep(60)
    assert bench.registry.questions - before == 4, "after 0, 2, 6 and 14 minutes"
    bench.publish(2)
    bench.clock.sleep(3600)
    bench.check()
    assert bench.runs() == 2


def cut_off(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    """The power goes just after the new containers started."""
    with monkeypatch.context() as patch:
        patch.setattr(
            Health, "wait", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt)
        )
        with pytest.raises(KeyboardInterrupt):
            bench.check()


def test_P4_a_restart_in_the_middle_ends_on_the_last_healthy_version(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.publish(2)
    cut_off(bench, monkeypatch)
    assert bench.runs() == 2
    bench.registry.tags["release"] = RegistryError("no network yet")
    assert bench.check() == 1
    assert bench.runs() == 1
    assert "the deploy of commit commit2 was cut off" in bench.track().problem
    bench.publish(2)
    bench.clock.sleep(600)
    bench.check()
    assert bench.runs() == 2, "the restart may have had another reason"


def test_P4_a_release_that_was_cut_off_twice_is_given_up(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.publish(2)
    for _ in range(2):
        cut_off(bench, monkeypatch)
        bench.clock.sleep(600)
        with monkeypatch.context() as patch:
            patch.setattr(bench.registry, "digest", lambda *_: release(1).digest)
            bench.check()
        bench.clock.sleep(600)
    bench.check()
    assert bench.runs() == 1


def test_P4_apply_after_a_restart_in_the_middle_names_the_healthy_version(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.publish(2)
    cut_off(bench, monkeypatch)
    assert bench.prepare() == 0
    assert release(1).digest in (bench.app.folder / ".env").read_text()


def test_P5_going_back_stays_until_a_newer_release(bench: Bench) -> None:
    for number in (2, 3):
        bench.publish(number)
        bench.check()
    assert commands.run_rollback(bench.server, BLOG) == 0
    assert (bench.runs(), bench.runs("mailer")) == (2, 2)
    for _ in range(3):
        bench.check()
        bench.clock.sleep(700)
    assert bench.runs() == 2
    assert commands.run_rollback(bench.server, BLOG) == 0
    assert bench.runs() == 1
    with pytest.raises(DeployError, match="blog: there is no older release"):
        commands.run_rollback(bench.server, BLOG)
    bench.publish(4)
    bench.check()
    assert bench.runs() == 4


def test_P5_three_releases_are_kept(bench: Bench) -> None:
    for number in (2, 3, 4, 5):
        bench.publish(number)
        bench.check()
    assert [kept.number for kept in bench.track().kept] == [5, 4, 3]


def test_apply_never_changes_the_version(bench: Bench) -> None:
    bench.publish(2)
    assert bench.prepare() == 0
    assert release(1).digest in (bench.app.folder / ".env").read_text()


def test_apply_and_deploys_keep_out_of_each_others_way(bench: Bench) -> None:
    bench.publish(2)
    bench.pause.touch()
    began = bench.pause.stat().st_mtime
    bench.clock.time = bench.clock.time.fromtimestamp(began, bench.clock.time.tzinfo)
    bench.clock.sleep(29 * 60)
    bench.check()
    assert bench.runs() == 1
    bench.clock.sleep(2 * 60)
    bench.check()
    assert bench.runs() == 2, "an interrupted bin/apply does not stop deploys for good"


def test_P8_each_version_has_its_own_releases(ab_bench: Bench) -> None:
    bench = ab_bench
    bench.docker.broken.add(release(5).digest)
    bench.publish(4, "release-b")
    bench.check()
    assert (bench.runs("web"), bench.runs("web-b"), bench.runs("mailer")) == (1, 4, 1)
    bench.publish(5, "release-b")
    bench.publish(6, "release")
    bench.check()
    assert (bench.runs("web"), bench.runs("web-b"), bench.runs("mailer")) == (6, 4, 6)
    chosen = argparse.Namespace(app="blog", version="b")
    commands.run_rollback(bench.server, chosen)
    assert (bench.runs("web"), bench.runs("web-b")) == (6, 1)


def test_P5_an_unknown_app_or_version_is_named(bench: Bench) -> None:
    with pytest.raises(DeployError, match="no app 'shop' with releases.*only: blog"):
        commands.run_rollback(
            bench.server, argparse.Namespace(app="shop", version=None)
        )
    with pytest.raises(DeployError, match="blog has no version 'b'"):
        commands.run_rollback(bench.server, argparse.Namespace(app="blog", version="b"))


def test_P7_verify_can_read_what_runs(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.publish(2)
    asked = bench.clock.now()
    bench.check()
    printed(capsys)
    commands.run_list(bench.server, NOTHING)
    [line] = printed(capsys)
    assert line["app"] == "blog" and line["services"] == ["web", "mailer"]
    assert line["image"] == f"{IMAGE}@{release(2).digest}"
    assert line["commit"] == "commit2" and line["problem"] is None
    assert line["checked"] == asked.isoformat()


def test_R4_cleaning_up_keeps_the_releases_for_going_back(bench: Bench) -> None:
    for number in (2, 3, 4):
        bench.publish(number)
        bench.check()
    images = [
        {
            "ID": f"id{n}",
            "Repository": IMAGE,
            "Tag": "<none>",
            "Digest": release(n).digest,
        }
        for n in (1, 2, 3, 4)
    ]
    images.append(
        {"ID": "db", "Repository": "postgres", "Tag": "18", "Digest": "sha256:0"}
    )
    images.append(
        {"ID": "old", "Repository": "redis", "Tag": "7", "Digest": "sha256:1"}
    )
    shown = "\n".join(map(json.dumps, images))
    kept = bench.state.kept_images([bench.app])
    old = f"{IMAGE}@{release(1).digest}"
    assert commands.unused(shown, {"db", "id4"}, kept) == [old, "redis:7"]
