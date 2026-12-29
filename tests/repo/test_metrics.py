"""M1, M2: the numbers that a server writes down about itself."""

import json
import os
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_server import FakeEngine, container, write_cgroup
from vps_backup import settings as backup_settings
from vps_backup.state import State as Backups
from vps_deploy.settings import App as Follower
from vps_deploy.signatures import Release
from vps_deploy.state import State as Deploys
from vps_deploy.web import Answer, NoAnswer
from vps_metrics import books
from vps_metrics.collecting import Collector, Source
from vps_metrics.containers import container_numbers, log_files
from vps_metrics.docker import Docker, DockerError
from vps_metrics.files import write
from vps_metrics.health import Website, health_numbers
from vps_metrics.logins import wrong_passwords
from vps_metrics.numbers import Number, as_text
from vps_metrics.server import Server, write_round
from vps_metrics.settings import Settings

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)


def value(numbers: list[Number], name: str, **labels: str) -> float:
    found = [n.value for n in numbers if n.name == name and n.labels == labels]
    assert len(found) == 1, f"{name} {labels} is there {len(found)} times"
    return found[0]


def test_M8_numbers_are_written_in_the_open_format() -> None:
    numbers = [
        Number("vps_a", {"app": "blog", "part": 'a"b\\c\nd'}, 1.5),
        Number("vps_b", {}, 1767009600),
        Number("vps_a", {"app": "shop"}, 0),
    ]
    assert as_text(numbers) == (
        'vps_a{app="blog",part="a\\"b\\\\c\\nd"} 1.5\n'
        'vps_a{app="shop"} 0\n'
        "vps_b 1767009600\n"
    )


def test_M1_container_has_its_use_and_its_limits(tmp_path: Path) -> None:
    write_cgroup(tmp_path, "app-blog-web-id", out_of_memory=1)
    docker = Docker(FakeEngine([container("app-blog", "web")]))
    numbers = container_numbers(docker.containers(), tmp_path)
    blog = {"app": "blog", "container": "web"}
    assert value(numbers, "vps_container_running", **blog) == 1
    assert value(numbers, "vps_container_restarts_total", **blog) == 2
    assert value(numbers, "vps_container_cpu_seconds_total", **blog) == 2.5
    assert value(numbers, "vps_container_cpu_limit", **blog) == 0.5
    assert value(numbers, "vps_container_memory_limit_bytes", **blog) == 536870912
    assert value(numbers, "vps_container_out_of_memory_total", **blog) == 1


def test_M1_memory_leaves_out_what_linux_can_take_back(tmp_path: Path) -> None:
    """Otherwise a database that reads files always seems to be full."""
    write_cgroup(tmp_path, "app-blog-web-id")
    docker = Docker(FakeEngine([container("app-blog", "web")]))
    numbers = container_numbers(docker.containers(), tmp_path)
    blog = {"app": "blog", "container": "web"}
    assert value(numbers, "vps_container_memory_bytes", **blog) == 200000000


def test_M1_stopped_container_is_down_and_uses_nothing(tmp_path: Path) -> None:
    docker = Docker(FakeEngine([container("app-blog", "web", running=False)]))
    numbers = container_numbers(docker.containers(), tmp_path)
    assert value(numbers, "vps_container_running", app="blog", container="web") == 0
    assert "vps_container_memory_bytes" not in {number.name for number in numbers}


def test_M1_container_that_is_removed_meanwhile_does_not_hide_others() -> None:
    engine = FakeEngine([container("app-blog", "web"), container("app-shop", "web")])
    engine.gone.add("app-blog-web-id")
    assert [found.app for found in Docker(engine).containers()] == ["shop"]


def test_M1_no_app_can_pretend_to_be_the_web_server() -> None:
    engine = FakeEngine([container("web", "caddy"), container("app-web", "caddy")])
    assert [found.app for found in Docker(engine).containers()] == ["_web", "web"]


def test_M1_containers_that_belong_to_nothing_are_left_out() -> None:
    """Such as the throwaway databases of the monthly rehearsal."""
    stranger = container("x", "y")
    stranger["Config"]["Labels"] = {}
    assert Docker(FakeEngine([stranger])).containers() == []


def test_M1_collector_learns_which_log_belongs_to_which_app() -> None:
    docker = Docker(FakeEngine([container("app-blog", "web")]))
    assert log_files(docker.containers()) == [
        {
            "targets": ["localhost"],
            "labels": {
                "__path__": "/run/vps-logs/app-blog-web-id/app-blog-web-id-json.log",
                "app": "blog",
                "container": "web",
            },
        }
    ]


class FakeWeb:
    def __init__(self, status: int | None) -> None:
        self.status = status
        self.asked: list[tuple[str, dict[str, str]]] = []

    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer:
        self.asked.append((address, headers))
        if self.status is None:
            raise NoAnswer("timed out")
        return Answer(self.status, {}, "")


BLOG = Website("blog", "web", 8080, "/healthz", "blog.example.com")


@pytest.mark.parametrize(("status", "healthy"), [(200, 1), (500, 0), (302, 0)])
def test_M1_health_is_asked_like_a_visitor(status: int, healthy: int) -> None:
    web = FakeWeb(status)
    containers = Docker(FakeEngine([container("app-blog", "web")])).containers()
    numbers = health_numbers([BLOG], containers, web)
    assert value(numbers, "vps_app_healthy", app="blog", container="web") == healthy
    [(address, headers)] = web.asked
    assert address == "http://172.18.0.2:8080/healthz"
    assert headers["Host"] == "blog.example.com"


@pytest.mark.parametrize("containers", [[], [container("app-blog", "web", False)]])
def test_M1_app_without_a_running_container_is_not_healthy(containers: list) -> None:
    found = Docker(FakeEngine(containers)).containers()
    numbers = health_numbers([BLOG], found, FakeWeb(200))
    assert value(numbers, "vps_app_healthy", app="blog", container="web") == 0


def test_M1_app_that_does_not_answer_is_not_healthy() -> None:
    containers = Docker(FakeEngine([container("app-blog", "web")])).containers()
    numbers = health_numbers([BLOG], containers, FakeWeb(None))
    assert value(numbers, "vps_app_healthy", app="blog", container="web") == 0


def test_B1_age_of_every_copy_is_known(tmp_path: Path) -> None:
    app = backup_settings.App.parse(
        {"name": "blog", "writable": ["/data"], "databases": []}
    )
    state = Backups(tmp_path / "state.json")
    numbers = books.backup_numbers([app], state)
    assert value(numbers, "vps_backup_last_copy_seconds", app="blog", part="files") == 0
    state.remember_copy("blog", "files", NOW)
    numbers = books.backup_numbers([app], state)
    copied = value(numbers, "vps_backup_last_copy_seconds", app="blog", part="files")
    assert copied == NOW.timestamp()


def test_B5_failed_rehearsal_is_known(tmp_path: Path) -> None:
    app = backup_settings.App.parse({"name": "blog", "writable": [], "databases": []})
    state = Backups(tmp_path / "state.json")
    assert books.backup_numbers([app], state) == []  # the first is weeks away
    state.remember_rehearsal("blog", NOW, None)
    numbers = books.backup_numbers([app], state)
    assert value(numbers, "vps_backup_rehearsal_ok", app="blog") == 1
    state.remember_rehearsal("blog", NOW, "it is empty")
    numbers = books.backup_numbers([app], state)
    assert value(numbers, "vps_backup_rehearsal_ok", app="blog") == 0


def test_M9_age_of_the_long_term_copy_is_known(tmp_path: Path) -> None:
    steps = {"collect": tmp_path / "collected", "upload": tmp_path / "uploaded"}
    assert books.archive_numbers(steps) == []  # without a storage
    for later, file in enumerate(steps.values()):
        file.touch()
        os.utime(file, (NOW.timestamp() + later, NOW.timestamp() + later))
    numbers = books.archive_numbers(steps)
    known = "vps_archive_last_success_seconds"
    assert value(numbers, known, step="collect") == NOW.timestamp()
    assert value(numbers, known, step="upload") == NOW.timestamp() + 1


def follower() -> Follower:
    version = {"name": "", "service": "web", "tag": "release"}
    return Follower.parse(
        {"name": "blog", "image": "ghcr.io/example/blog", "key_file": "/k"}
        | {"signed_for": "blog", "versions": [version], "workers": []}
        | {"port": 8080, "health": "/healthz", "domain": "blog.example.com"}
    )


def test_P4_release_that_does_not_work_is_known(tmp_path: Path) -> None:
    app, state = follower(), Deploys(tmp_path / "state.json")
    numbers = books.deploy_numbers([app], state)
    assert value(numbers, "vps_deploy_failed", app="blog", release="release") == 0
    release = Release(digest="sha256:1", commit="abc", number=1)
    track = state.track(app, "release").begin(release).fail("it answered 500")
    state.save(app, "release", track.answered("sha256:1", NOW))
    numbers = books.deploy_numbers([app], state)
    assert value(numbers, "vps_deploy_failed", app="blog", release="release") == 1


def test_M1_one_source_that_fails_does_not_stop_the_others(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken() -> list[Number]:
        raise DockerError("Docker did not answer")

    sources = [Source("docker", broken), Source("books", lambda: [Number("b", {}, 1)])]
    collector = Collector(sources)
    numbers = collector.collect(NOW)
    assert value(numbers, "b") == 1
    assert value(numbers, "vps_metrics_source_ok", source="docker") == 0
    assert value(numbers, "vps_metrics_source_ok", source="books") == 1
    assert value(numbers, "vps_metrics_written_seconds") == NOW.timestamp()
    collector.collect(NOW)
    [line] = capsys.readouterr().out.splitlines()  # once, and not every 15 seconds
    assert json.loads(line)["source"] == "docker"


def test_M1_nobody_reads_half_a_file(tmp_path: Path) -> None:
    file = tmp_path / "server.prom"
    write(file, "old")
    write(file, "new")
    assert file.read_text() == "new"
    assert [found.name for found in tmp_path.iterdir()] == ["server.prom"]
    assert file.stat().st_mode & 0o777 == 0o644


def test_W1_date_of_a_certificate_is_read_once(tmp_path: Path) -> None:
    file = tmp_path / "zone.pem"
    file.write_text("certificate")
    asked = []

    def read(certificate: Path) -> datetime:
        asked.append(certificate)
        return NOW

    dates = books.Certificates(read)
    assert [dates.expiry(file), dates.expiry(file)] == [NOW, NOW]
    assert asked == [file]


def test_W1_missing_certificate_counts_as_expired(tmp_path: Path) -> None:
    dates = books.Certificates(lambda _: NOW)
    numbers = books.expiry_numbers({"blog.example.com": tmp_path / "none"}, {}, dates)
    assert value(numbers, "vps_expires_seconds", what="blog.example.com") == 0


def test_S10_date_of_a_token_is_passed_on(tmp_path: Path) -> None:
    dates = books.Certificates(lambda _: NOW)
    numbers = books.expiry_numbers({}, {"registry token": NOW}, dates)
    assert value(numbers, "vps_expires_seconds", what="registry token") == (
        NOW.timestamp()
    )


def test_W1_newest_certificate_of_a_website_counts(tmp_path: Path) -> None:
    """Caddy keeps one folder for each authority that it ever used."""
    for authority, changed in {"old": 1000, "new": 2000}.items():
        folder = tmp_path / authority / "blog.example.com"
        folder.mkdir(parents=True)
        file = folder / "blog.example.com.crt"
        file.write_text(authority)
        os.utime(file, (changed, changed))
    found = books.website_certificates(
        ["blog.example.com", "new.example.com"], tmp_path
    )
    assert found["blog.example.com"].read_text() == "new"
    assert not found["new.example.com"].exists()


def wrong_password(minutes_ago: float, status: int = 1) -> bytes:
    """One record of pam_faillock. A status of 1 means that it counts."""
    when = int((NOW - timedelta(minutes=minutes_ago)).timestamp())
    return struct.pack("=52sHHQ", b"/dev/pts/0", 0, status, when)


def test_M1_wrong_passwords_in_a_row_are_counted(tmp_path: Path) -> None:
    at_a_terminal = 1 | 4
    records = [wrong_password(1), wrong_password(2, at_a_terminal), wrong_password(9)]
    ignored = [wrong_password(1, status=0), wrong_password(11)]
    (tmp_path / "alice").write_bytes(b"".join(records + ignored))
    (tmp_path / "bob").write_bytes(b"")  # empty after a right one
    numbers = wrong_passwords(tmp_path, NOW)
    assert value(numbers, "vps_wrong_passwords", user="alice") == 3
    assert value(numbers, "vps_wrong_passwords", user="bob") == 0


def test_M1_nobody_typed_a_password_since_the_server_started(tmp_path: Path) -> None:
    assert wrong_passwords(tmp_path / "missing", NOW) == []


def test_M1_wrong_passwords_in_an_unknown_form_are_no_zero(tmp_path: Path) -> None:
    (tmp_path / "alice").write_bytes(wrong_password(1)[:-1])
    with pytest.raises(ValueError, match="alice.*63 bytes.*64"):
        wrong_passwords(tmp_path, NOW)


def test_M1_one_round_writes_both_files(tmp_path: Path) -> None:
    write_cgroup(tmp_path / "cgroups", "app-blog-web-id")
    server = Server(
        settings=Settings.parse({"websites": [vars(BLOG)]}),
        docker=Docker(FakeEngine([container("app-blog", "web")])),
        web=FakeWeb(200),
        certificates=books.Certificates(lambda _: NOW),
        cgroups=tmp_path / "cgroups",
        lockout=tmp_path / "lockout",
    )
    (tmp_path / "lockout").mkdir()
    (tmp_path / "lockout" / "alice").write_bytes(b"")
    folder = tmp_path / "run"
    folder.mkdir()
    write_round(server.collector(), server, folder, NOW)
    text = (folder / "server.prom").read_text()
    assert 'vps_wrong_passwords{user="alice"} 0\n' in text
    assert 'vps_app_healthy{app="blog",container="web"} 1\n' in text
    assert 'vps_container_running{app="blog",container="web"} 1\n' in text
    [target] = json.loads((folder / "containers.json").read_text())
    assert target["labels"]["app"] == "blog"


def test_M1_docker_that_is_away_keeps_the_list_of_logs(tmp_path: Path) -> None:
    """Otherwise the collector would stop reading them while Docker restarts."""
    (tmp_path / "containers.json").write_text("from before")
    server = Server(
        settings=Settings.parse({"websites": []}),
        docker=Docker(FakeEngine([], is_away=True)),
        web=FakeWeb(200),
        certificates=books.Certificates(lambda _: NOW),
    )
    write_round(server.collector(), server, tmp_path, NOW)
    assert (tmp_path / "containers.json").read_text() == "from before"
    assert 'source_ok{source="docker"} 0' in (tmp_path / "server.prom").read_text()
