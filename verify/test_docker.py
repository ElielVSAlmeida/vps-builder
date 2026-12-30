"""Docker itself, before any app. One test per requirement (PRD sections 6 and 9)."""

import json
import warnings
from typing import Any

import probe
from app_files import App
from conftest import Server

NIGHT = range(2, 5)  # hours, so 02:00 to 04:59


def docker_info(server: Server) -> dict[str, Any]:
    return json.loads(server.as_root("docker info --format json"))


def test_C1_users_in_containers_are_separated(
    server: Server, settings: dict[str, Any]
) -> None:
    info = docker_info(server)
    assert "name=userns" in info["SecurityOptions"]
    assert info["Driver"] == "overlay2", "the other image storage ignores userns-remap"
    first = settings["container_user_offset"]
    for file in ("/etc/subuid", "/etc/subgid"):
        ranges = server.as_root(f"grep ^dockremap: {file}").splitlines()
        assert ranges == [f"dockremap:{first}:65536"], file


def test_C2_docker_only_listens_on_this_server(server: Server) -> None:
    listening = server.as_root("ss --tcp --listening --numeric --processes -H")
    assert "dockerd" not in listening
    # Whoever can use the socket is root, without a password (A5).
    group = server.as_root("getent group docker").split(":")
    assert group[3] == "", f"these people are in the group docker: {group[3]}"


def test_R1_logs_of_containers_have_a_size_cap(server: Server) -> None:
    with probe.container(server) as container:
        shown = json.loads(server.as_root(f"docker inspect {container}"))
    assert shown[0]["HostConfig"]["LogConfig"] == {
        "Type": "json-file",
        "Config": {"max-file": "5", "max-size": "10m"},
    }


def test_R3_there_is_a_small_swap_file(server: Server) -> None:
    sizes = server.as_root("swapon --show=NAME,SIZE --bytes --noheadings --raw")
    swap = dict(line.split() for line in sizes.splitlines())
    assert int(swap["/swapfile"]) > 900_000_000


def test_R6_there_are_not_too_many_apps(server: Server, apps: list[App]) -> None:
    """Only a warning: apps that are seldom busy can share a processor."""
    processors = int(server.as_operator("nproc --all"))
    enough = max(1, processors - 1)
    if len(apps) > enough:
        warnings.warn(
            f"{len(apps)} apps on {processors} processors: more than {enough} can slow"
            " each other down when they are busy at the same time"
        )


def test_R4_unused_images_are_removed_at_night(server: Server) -> None:
    timers = "systemctl list-timers docker-cleanup.timer --output=json"
    listed = json.loads(server.as_root(timers))
    assert listed, "the timer is not running"
    hour = server.as_root(f"date --date=@{listed[0]['next'] // 1_000_000} +%-H")
    assert int(hour) in NIGHT


def test_H2_docker_updates_itself_within_its_major_version(server: Server) -> None:
    settings = server.as_operator("apt-config dump")
    assert "origin=Docker,label=Docker CE" in settings
    for package, major in {"docker-ce": "5:29.", "containerd.io": "2."}.items():
        policy = server.as_operator(f"apt-cache policy {package}").splitlines()
        chosen = next(line for line in policy if "Candidate:" in line).split()[1]
        assert chosen.startswith(major), f"{package} would become {chosen}"
    pinned = server.as_operator("cat /etc/apt/preferences.d/docker")
    assert "Pin: version 5:29.*" in pinned
