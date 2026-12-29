"""P2, P4, C5: apps that follow releases run a signed one, and new ones arrive."""

import json
import shlex
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app_files import App
from conftest import Server

type Version = dict[str, Any]  # one line of "vps-deploy list"

ASKED_WITHIN = timedelta(minutes=5)


@pytest.fixture(scope="module")
def followers(apps: list[App]) -> dict[str, App]:
    """Apps with a fixed image never change by themselves."""
    found = {app.name: app for app in apps if app.release}
    if not found:
        pytest.skip("no app follows releases")
    return found


def late(server: Server, versions: list[Version]) -> dict[str, str]:
    now = datetime.fromtimestamp(int(server.as_root("date +%s")), UTC)
    return {
        f"{version['app']}:{version['tag']}": version["checked"] or "never"
        for version in versions
        if not version["checked"]
        or now - datetime.fromisoformat(version["checked"]) > ASKED_WITHIN
    }


@pytest.fixture(scope="module")
def versions(server: Server, followers: dict[str, App]) -> list[Version]:
    """Waits for the timer, because no release is looked for while bin/apply runs."""
    for _ in range(9):
        lines = server.as_root("vps-deploy list").splitlines()
        found = [json.loads(line) for line in lines]
        if not late(server, found):
            break
        time.sleep(10)
    return found


def test_P2_new_releases_are_looked_for(
    server: Server, followers: dict[str, App], versions: list[Version]
) -> None:
    for question in ("is-active", "is-enabled"):
        assert server.as_root(f"systemctl {question} vps-deploy.timer || true") in (
            "active",
            "enabled",
        )
    assert {version["app"] for version in versions} == set(followers)
    overdue = late(server, versions)
    assert not overdue, f"see 'journalctl -u vps-deploy' on the server: {overdue}"


def test_P4_the_newest_release_works(versions: list[Version]) -> None:
    """Otherwise the version from before runs, and nobody would notice."""
    wrong = {v["app"]: v["problem"] for v in versions if v["problem"]}
    assert not wrong, f"see 'journalctl -u vps-deploy' on the server: {wrong}"


def test_P4_containers_run_the_version_that_the_server_chose(
    server: Server, versions: list[Version]
) -> None:
    wrong = {}
    for version in versions:
        for service in version["services"]:
            name = f"app-{version['app']}-{service}-1"
            # Without --format, because Ansible takes its double braces for a template.
            shown = json.loads(server.as_root(f"docker inspect {name} || true"))
            image = shown[0]["Config"]["Image"] if shown else "nothing"
            if image != version["image"]:
                wrong[name] = f"runs {image}, expected {version['image']}"
    assert not wrong


def test_C5_every_running_release_is_signed(
    server: Server, followers: dict[str, App], versions: list[Version]
) -> None:
    """With the key from the config repo, not the one that the server has."""
    refused = {}
    for version in versions:
        release = followers[version["app"]].release
        key = shlex.quote(release["key"])
        signed_for = release.get("app", version["app"])
        notes = f"-a app={signed_for} -a tag={version['tag']}"
        no_service = "--rekor-threshold 0 --timestamp-threshold 0"
        answer = server.as_root(
            f"key=$(mktemp); printf %s {key} > $key; "
            f"said=$(HOME=/root cosign verify --key $key {no_service} {notes} "
            f"{version['image']} 2>&1 >/dev/null) && said=signed; "
            'rm $key; echo "$said" | tail -1'
        )
        if answer != "signed":
            refused[version["app"]] = answer
    assert not refused
