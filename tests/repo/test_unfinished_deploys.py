"""P4: apps whose first release does not work, is missing, or comes back after months."""

import argparse
from dataclasses import replace
from pathlib import Path

import pytest
from fake_web import FakeWeb
from test_deploying import BLOG, IMAGE, NOTHING, Bench, printed, release
from vps_deploy import commands
from vps_deploy.errors import DeployError
from vps_deploy.registry import Registry, RegistryError
from vps_deploy.settings import Version
from vps_deploy.web import Answer

ONE = [Version("", "web", "release")]
BOTH = [Version("a", "web", "release"), Version("b", "web-b", "release-b")]


@pytest.fixture
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bench:
    """bin/apply chose release 1, but nobody knows yet whether it works."""
    monkeypatch.setattr("vps_deploy.settings.APPS", tmp_path / "apps")
    return Bench(tmp_path, confirmed=False)


def chosen(bench: Bench) -> str:
    return (bench.app.folder / ".env").read_text()


def follow(bench: Bench, versions: list[Version]) -> None:
    """What bin/apply does first after a change in the app's file."""
    bench.app = replace(bench.app, versions=versions)
    commands.run_forget(bench.server, NOTHING)


def test_P4_a_broken_first_release_makes_room_for_the_fixed_one(bench: Bench) -> None:
    bench.publish(2)
    bench.prepare()
    assert release(2).digest in chosen(bench)
    commands.run_confirm(bench.server, BLOG)
    bench.publish(3)
    bench.prepare()
    assert release(2).digest in chosen(bench), "bin/apply never replaces one that works"


def test_P5_a_release_that_never_worked_is_nothing_to_go_back_to(bench: Bench) -> None:
    bench.publish(2)
    bench.check()
    assert bench.runs() == 2
    with pytest.raises(DeployError, match="no older release"):
        commands.run_rollback(bench.server, BLOG)


def test_P5_the_first_release_that_worked_is_one_to_go_back_to(bench: Bench) -> None:
    commands.run_confirm(bench.server, BLOG)
    bench.publish(2)
    bench.check()
    commands.run_rollback(bench.server, BLOG)
    assert bench.runs() == 1


def test_R4_the_image_of_a_first_release_is_not_cleaned_up(bench: Bench) -> None:
    kept = bench.state.kept_images([bench.app])
    assert kept == {f"{IMAGE}@{release(1).digest}"}


def test_P8_a_version_without_a_release_does_no_harm(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    commands.run_confirm(bench.server, BLOG)
    follow(bench, BOTH)
    bench.registry.tags["release-b"] = RegistryError("there is no such tag")
    with pytest.raises(DeployError):
        bench.prepare()
    bench.publish(2)
    printed(capsys)
    bench.docker.commands.clear()
    assert bench.check() == 1
    assert (bench.runs(), bench.docker.commands) == (1, [])
    assert "no release of release-b yet" in bench.track().problem
    assert bench.check() == 0, "it is reported once"
    with pytest.raises(DeployError, match="no release of release-b yet"):
        commands.run_rollback(
            bench.server, argparse.Namespace(app="blog", version=None)
        )
    bench.publish(5, "release-b")
    bench.prepare()
    bench.docker.running["web-b"] = release(5).digest
    bench.clock.sleep(700)
    bench.check()
    assert (bench.runs(), bench.runs("web-b")) == (2, 5)


def test_P4_a_deploy_that_was_cut_off_before_such_a_change_ends_too(
    bench: Bench,
) -> None:
    commands.run_confirm(bench.server, BLOG)
    bench.state.save(bench.app, "release", bench.track().begin(release(2)))
    bench.app = replace(bench.app, versions=BOTH)
    assert bench.check() == 1
    assert bench.track().starting is None


def test_P4_a_tag_that_comes_back_starts_with_its_newest_release(bench: Bench) -> None:
    follow(bench, BOTH)
    bench.publish(5, "release-b")
    bench.prepare()
    commands.run_confirm(bench.server, BLOG)
    follow(bench, ONE)
    bench.publish(60, "release-b")
    follow(bench, BOTH)
    bench.prepare()
    assert release(60).digest in chosen(bench)
    assert release(1).digest in chosen(bench), "the other version did not change"


def test_C5_a_tag_that_comes_back_does_not_accept_an_older_release(
    bench: Bench,
) -> None:
    follow(bench, BOTH)
    bench.publish(5, "release-b")
    bench.prepare()
    follow(bench, ONE)
    follow(bench, BOTH)
    bench.publish(4, "release-b")
    with pytest.raises(DeployError, match="not newer"):
        bench.prepare()
    bench.publish(5, "release-b")
    assert bench.prepare() == 0, "nothing newer was published since"


def test_P4_the_reason_stays_until_there_is_a_newer_release(bench: Bench) -> None:
    bench.docker.broken.add(release(2).digest)
    bench.publish(2)
    assert bench.check() == 1
    reason = bench.track().problem
    assert "did not answer 200" in reason
    bench.clock.sleep(700)
    assert bench.check() == 0, "it is reported once"
    assert bench.track().problem == reason
    bench.registry.tags["release"] = RegistryError("ghcr.io did not answer")
    bench.check()
    bench.publish(2)
    bench.check()
    assert bench.track().problem == reason
    bench.publish(3)
    bench.check()
    assert (bench.runs(), bench.track().problem) == (3, None)


def test_P5_going_back_by_hand_is_not_a_problem(bench: Bench) -> None:
    commands.run_confirm(bench.server, BLOG)
    bench.publish(2)
    bench.check()
    commands.run_rollback(bench.server, BLOG)
    bench.clock.sleep(700)
    assert bench.check() == 0
    assert (bench.runs(), bench.track().problem) == (1, None)


@pytest.mark.parametrize("body", ["<html>", "{}", "[]"])
def test_P2_a_strange_answer_does_not_stop_the_other_apps(
    bench: Bench, body: str
) -> None:
    commands.run_confirm(bench.server, BLOG)
    asks = {"www-authenticate": 'Bearer realm="https://ghcr.io/token"'}
    web = FakeWeb([Answer(401, asks, ""), Answer(200, {}, body)])
    bench.registry = Registry(web, {})
    assert bench.check() == 1
    assert "did not give a token" in bench.track().problem


def test_P2_a_mistake_in_one_app_does_not_stop_the_others(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def break_down(*_: object) -> str:
        raise ZeroDivisionError("a mistake in this program")

    monkeypatch.setattr(bench.registry, "digest", break_down)
    assert bench.check() == 1
    assert bench.track().problem == "ZeroDivisionError: a mistake in this program"
