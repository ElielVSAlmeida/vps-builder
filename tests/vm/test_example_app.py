"""The example in docs/app-guide.md works, on a computer with Docker and on the server.

Needs the test machines: tests/vm/start
"""

import base64
import json
import re
from pathlib import Path
from textwrap import dedent
from typing import Any

import bench
import pytest
import yaml

pytestmark = pytest.mark.usefixtures("installed_server")

EXAMPLE = bench.PROJECT / "examples/app"
GUIDE = bench.PROJECT / "docs/app-guide.md"
FOLDER = "/opt/example"
COMPOSE = f"cd {FOLDER} && docker compose"
REGISTRY = (
    "docker.io/library/registry:3"
    "@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)
SERVICES = ("web", "mailer", "postgres")

type Settings = dict[str, Any]


def test_C4_example_app_runs_under_the_rules_of_the_guide(tmp_path: Path) -> None:
    """One test, because the server needs the image that the first half builds."""
    start_on_the_computer()
    check_on_the_computer()
    on_the_computer = [restrictions(f"blog-{name}-1") for name in SERVICES]
    save_old_database()
    check_that_it_stops_when_told()
    image = publish()
    bench.as_root(f"{COMPOSE} down --volumes")

    put_on_the_server(image, tmp_path)
    live = json.loads(bench.fetch("https://blog.example.com/").stdout)
    assert live["has_mail_password"] and live["has_database_url"] and live["last_job"]
    assert [restrictions(f"app-blog-{name}-1") for name in SERVICES] == on_the_computer
    check_that_old_data_can_move_in()


def start_on_the_computer() -> None:
    """web1 plays the developer's computer, because it has Docker."""
    script = [f"umask 022; mkdir -p {FOLDER}/dev-secrets && cd {FOLDER}"]
    for name in ("Dockerfile", "start", "app.py", "compose.yml"):
        content = base64.b64encode((EXAMPLE / name).read_bytes()).decode()
        script.append(f"echo {content} | base64 -d > {name}")
    for name in ("mail_password", "postgres_password"):
        script.append(f"openssl rand -hex 24 > dev-secrets/{name}")
    bench.as_root("\n".join(script))
    # Developers have this with Docker already. The server has no use for it, so its rules
    # about versions (H2) refuse it, and are left out here.
    without_rules = "-o Dir::Etc::PreferencesParts=/var/empty"
    install = f"apt-get install -qy {without_rules} docker-buildx-plugin"
    bench.as_root(f"apt-get update -q && {install}")
    bench.as_root(f"{COMPOSE} up --build --detach --wait")


def check_on_the_computer() -> None:
    curl = "curl -fsS --retry 20 --retry-delay 1 --retry-all-errors"
    page = "http://localhost:8080"
    ready = bench.as_root(f"{curl} {page}/healthz 2>/dev/null")
    assert json.loads(ready) == {"ready": True}
    first_job = f"{COMPOSE} logs mailer | grep -q 'job done'"
    bench.as_root(f'timeout 20 sh -c "until {first_job}; do sleep 1; done"')
    seen = json.loads(bench.as_root(f"{curl} {page}/ 2>/dev/null"))
    assert seen["has_mail_password"] and seen["has_database_url"]
    assert seen["last_job"], "the worker and the website do not share /data"


def check_that_it_stops_when_told() -> None:
    took = bench.as_root(f"{COMPOSE} stop web mailer && echo $SECONDS")
    assert int(took) < 5, "it had to be killed"
    log = bench.as_root(f"{COMPOSE} logs --no-color web mailer 2>&1")
    assert '"event": "stopping"' in log
    assert "denied" not in log and "read-only" not in log.lower()


def restrictions(container: str) -> Settings:
    """What Docker really enforces. Example: restrictions("blog-web-1")["CapDrop"]"""
    settings = json.loads(bench.as_root(f"docker inspect {container}"))[0]
    names = ("ReadonlyRootfs", "CapAdd", "CapDrop", "SecurityOpt", "Privileged", "Init")
    host = settings["HostConfig"]
    return {
        "user": settings["Config"]["User"],
        "tmp": host["Tmpfs"]["/tmp"],
        **{name: host.get(name) for name in names},
    }


def publish() -> str:
    """Push the image to a registry on web1 itself, and return its name with digest."""
    name = "localhost:5000/blog:1.0.0"
    bench.as_root(
        f"docker run --detach --publish 127.0.0.1:5000:5000 {REGISTRY} && sleep 3"
        f" && docker tag blog {name} && docker push {name}"
    )
    show = f"docker image inspect --format '{{{{json .RepoDigests}}}}' {name}"
    digests = json.loads(bench.as_root(show))
    return next(digest for digest in digests if digest.startswith("localhost:5000/"))


def put_on_the_server(image: str, folder: Path) -> None:
    example = yaml.safe_load((EXAMPLE / "deploy/blog.yml").read_text())

    def become_the_example(app: Settings) -> None:
        """All of its file, except the databases, which the test server has already."""
        app.update({**example, "image": image, "needs": app["needs"]})

    config = bench.config_with(folder, "apps/web1/blog.yml", become_the_example)
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]


def save_old_database() -> None:
    """The old app had 1000 notes. Their owner does not exist on the server."""
    psql = "docker exec blog-postgres-1 psql -U app -d app -c"
    dump = "docker exec blog-postgres-1 pg_dump -U app --no-owner --no-privileges app"
    bench.as_root(f"""set -e
        {psql} 'CREATE TABLE notes (id int PRIMARY KEY)'
        {psql} 'INSERT INTO notes SELECT generate_series(1, 1000)'
        {psql} 'CREATE ROLE old_owner' -c 'ALTER TABLE notes OWNER TO old_owner'
        {dump} > /root/old-database.sql""")


def check_that_old_data_can_move_in() -> None:
    """With the commands of the guide, on an app that has made its own tables already."""
    psql = "docker exec app-blog-postgres-1 psql -U app -d app -Atc"
    bench.as_root(f"{psql} 'CREATE TABLE notes (id int PRIMARY KEY)'")
    bench.as_root(f"{psql} 'INSERT INTO notes VALUES (1)'")
    moving = GUIDE.read_text().split("### Moving the data")[1]
    blocks = re.findall(r"```sh\n(.*?)```", moving, re.S)
    commands = next(block for block in blocks if "DROP DATABASE" in block)
    bench.as_root(f"set -e; cd /root\n{dedent(commands)}")
    assert bench.as_root(f"{psql} 'SELECT count(*) FROM notes'") == "1000\n"
