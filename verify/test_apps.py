"""The containers that run now, whoever started them (PRD sections 6 and 9)."""

import json
import shlex
from typing import Any

import probe
import pytest
import yaml
from app_files import App
from conftest import Server

type Container = dict[str, Any]

WEB_SERVER = "web-caddy-1"
# Prints the names of containers whose settings or log contain one of the secrets. The
# values stay on the server. Short ones would be found by accident, inside other words.
FIND_SECRETS = r"""
secrets=$(mktemp -p /dev/shm); trap 'rm -f "$secrets"' EXIT
for file in /srv/apps/*/secrets/* /srv/apps/*/adaptors/*/*_password; do
    [ ! -s "$file" ] || { cat "$file"; echo; }
done | grep -E '.{8,}' | sort -u > "$secrets"
[ -s "$secrets" ] || exit 0
for name in $(docker ps --all --format json | python3 -c '
import json, sys
for line in sys.stdin: print(json.loads(line)["Names"])'); do
    { docker inspect "$name"; docker logs "$name" 2>&1; } | grep -qF -f "$secrets" && echo "$name"
done
exit 0
"""


@pytest.fixture(scope="module")
def containers(server: Server) -> dict[str, Container]:
    """Every container on the server by name, also stopped ones."""
    shown = server.as_root("docker inspect $(docker ps --all --quiet) || true")
    return {found["Name"].lstrip("/"): found for found in json.loads(shown or "[]")}


def assert_none(broken: dict[str, Any], rule: str) -> None:
    assert not broken, f"{rule}, but: {broken}"


def test_C4_exactly_the_containers_in_the_config_run(
    containers: dict[str, Container], apps: list[App]
) -> None:
    expected = {name for app in apps for name in app.containers}
    if apps:
        expected.add(WEB_SERVER)
    running = {name for name, c in containers.items() if c["State"]["Running"]}
    assert running == expected
    unhealthy = {
        name: c["State"]
        for name, c in containers.items()
        if c["State"]["Restarting"]
        or c["State"].get("Health", {}).get("Status") == "unhealthy"
    }
    assert_none(unhealthy, "every container must be well")


def test_C4_every_app_says_it_is_ready(
    server: Server, containers: dict[str, Container], apps: list[App]
) -> None:
    for app, website in [(app, name) for app in apps for name in app.websites]:
        networks = containers[website]["NetworkSettings"]["Networks"]
        address = networks[f"app-{app.name}_edge"]["IPAddress"]
        url = f"http://{address}:{app.settings['port']}{app.settings['health']}"
        headers = f"-H 'Host: {app.domains[0]}' -H 'X-Forwarded-Proto: https'"
        status = server.as_operator(
            f"curl -s -m 10 -o /dev/null -w '%{{http_code}}' {headers} '{url}' || true"
        )
        assert status == "200", f"{website} answers {status} on {url}"


def test_C2_no_container_sees_the_docker_socket_or_the_server(
    containers: dict[str, Container],
) -> None:
    broken = {}
    for name, container in containers.items():
        own = "/srv/caddy/" if name == WEB_SERVER else f"/srv/apps/{app_of(name)}/"
        for mount in container["Mounts"]:
            if mount["Type"] != "bind" or not mount["Source"].startswith(own):
                broken[name] = mount.get("Source") or mount
        host = container["HostConfig"]
        if "host" in (
            host["NetworkMode"],
            host["PidMode"],
            host["IpcMode"],
            host["UsernsMode"],
        ):
            broken[name] = "shares a namespace with the server"
    assert_none(broken, "containers may only see folders of their own app (C2)")


def app_of(container: str) -> str:
    """app-blog-web-1 belongs to blog. No worker or database has a dash and "web" in it."""
    return container.removeprefix("app-").rsplit("-", 2)[0]


def test_C3_containers_have_no_extra_rights(containers: dict[str, Container]) -> None:
    broken = {}
    for name, container in containers.items():
        host = container["HostConfig"]
        added = ["CAP_NET_BIND_SERVICE"] if name == WEB_SERVER else []
        rights = {
            "is root": container["Config"]["User"].split(":")[0] in ("", "0", "root"),
            "privileged": host["Privileged"],
            "keeps capabilities": host["CapDrop"] != ["ALL"],
            "gets capabilities": (host["CapAdd"] or []) != added,
            "may gain rights": "no-new-privileges:true"
            not in (host["SecurityOpt"] or []),
            "can change its own files": not host["ReadonlyRootfs"],
            "has devices": bool(host["Devices"]),
        }
        if found := [right for right, has_it in rights.items() if has_it]:
            broken[name] = found
    assert_none(broken, "containers may not have extra rights (C3)")


def test_R1_every_container_has_limits(containers: dict[str, Container]) -> None:
    broken = {}
    for name, container in containers.items():
        host = container["HostConfig"]
        limits = {
            "memory": host["Memory"],
            "cpus": host["NanoCpus"],
            "processes": max(host["PidsLimit"] or 0, 0),
            "log size": host["LogConfig"]["Config"].get("max-size"),
        }
        if missing := [limit for limit, value in limits.items() if not value]:
            broken[name] = missing
    assert_none(broken, "every container needs limits (R1)")


def test_D7_only_the_web_server_has_public_ports(
    containers: dict[str, Container],
) -> None:
    published = {
        name: sorted(container["HostConfig"]["PortBindings"])
        for name, container in containers.items()
        if container["HostConfig"]["PortBindings"]
    }
    expected = {WEB_SERVER: ["443/tcp", "80/tcp"]} if WEB_SERVER in containers else {}
    assert published == expected


def test_N6_databases_have_no_way_out(
    server: Server, containers: dict[str, Container], apps: list[App]
) -> None:
    listed = server.as_root("docker network inspect $(docker network ls --quiet)")
    internal = {net["Name"] for net in json.loads(listed) if net["Internal"]}
    for app in apps:
        for database in app.databases:
            networks = list(containers[database]["NetworkSettings"]["Networks"])
            assert networks == [f"app-{app.name}_private"], database
            assert networks[0] in internal, f"{networks[0]} leads to the internet"


def test_N6_databases_want_the_right_password(server: Server, apps: list[App]) -> None:
    """The right one is read inside the container, so it never leaves the server."""
    tries = []
    for app in apps:
        for need, container in app.databases_by_need.items():
            login = shlex.quote(adaptor_login(need))
            right = f'PASSWORD="$(cat /run/secrets/{need}_password)"; export PASSWORD'
            for kind, setup in {"right": right, "wrong": "export PASSWORD=x"}.items():
                run = f"docker exec {container} sh -c {shlex.quote(setup)}'; '{login}"
                tries.append(
                    f"{run} >/dev/null 2>&1 && echo {container} {kind} || true"
                )
    if not tries:
        pytest.skip("no app uses a database")
    let_in = server.as_root("\n".join(tries)).splitlines()
    assert let_in == [f"{name} right" for app in apps for name in app.databases]


def adaptor_login(name: str) -> str:
    file = probe.PROJECT / "roles/apps/adaptors" / name / "adaptor.yml"
    return yaml.safe_load(file.read_text())["login"]


def knock_on(targets: list[str], shell: str) -> str:
    """Tries all targets at once, and says "open" or "closed" for each of them."""
    tries = [
        f"(nc -z -w 2 {target} && echo open {target} || echo closed {target}) &"
        for target in targets
    ]
    return "\n".join([f"{shell} <<'TRIES'", *tries, "wait", "TRIES"])


def ports_of(container: Container, name: str, apps: list[App]) -> set[str]:
    """What its image says, and for an app also its file: many images say nothing."""
    exposed = container["Config"].get("ExposedPorts") or {}
    said = {port.split("/")[0] for port in exposed if port.endswith("/tcp")}
    return said | {str(a.settings["port"]) for a in apps if name in a.websites}


def test_N6_containers_of_one_app_are_out_of_reach_of_others(
    server: Server, containers: dict[str, Container], apps: list[App]
) -> None:
    """A stranger tries every port that the server itself can reach."""
    targets = {
        f"{network['IPAddress']} {port}": name
        for name, container in containers.items()
        for network in container["NetworkSettings"]["Networks"].values()
        for port in ports_of(container, name, apps)
    }
    if not targets:
        pytest.skip("no container listens yet")
    from_server = server.as_root(knock_on(list(targets), "sh"))
    reachable = [t for t in targets if f"open {t}" in from_server.splitlines()]
    tried = {targets[target] for target in reachable}
    needed = {website for app in apps for website in app.websites}
    assert needed <= tried, f"NOT TESTED: the server cannot reach {needed - tried}"
    assert reachable, "NOT TESTED: the server itself reaches none of them"
    with probe.container(server) as stranger:
        answers = server.as_root(knock_on(reachable, f"docker exec -i {stranger} sh"))
    assert sorted(answers.splitlines()) == sorted(f"closed {t}" for t in reachable)


def test_S2_no_secret_is_in_settings_or_logs(server: Server) -> None:
    assert server.as_root(FIND_SECRETS) == ""


def test_S2_secrets_are_closed_to_other_users(server: Server) -> None:
    folders = "/srv/apps /srv/caddy"
    readable = f"find {folders} -maxdepth 0 -perm /077 2>/dev/null || true"
    assert server.as_root(readable) == ""
