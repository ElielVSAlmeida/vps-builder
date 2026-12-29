"""Machine states to start from. Each test gets its own copy, whatever ran before."""

import time
from functools import cache
from pathlib import Path

import ab_tests
import bench
import pytest
import releases

BOOT_ID = "cat /proc/sys/kernel/random/boot_id"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--reuse-install",
        action="store_true",
        help="use the server that the last test run installed, which saves minutes",
    )


@cache
def right_time_at_boot() -> float:
    """The right time at the moment this computer started.

    Asked over the internet once per run, because it takes about 13 seconds. This
    computer's own clock can be wrong or get corrected during a run. Its uptime cannot.
    """
    wait = "sudo systemctl restart chrony && chronyc waitsync 30 0 0 1 >&2"
    answer = bench.outside(f"{wait} && date +%s.%N")
    assert answer.returncode == 0, f"no time from the internet: {answer.stderr}"
    return float(answer.stdout) - time.clock_gettime(time.CLOCK_BOOTTIME)


def correct_clock() -> str:
    """A command that sets the clock of a machine whose state was just loaded.

    Clocks stand still in a snapshot. Ubuntu refuses package lists that are newer than
    the clock, and the storage refuses requests that are 15 minutes off. chrony only
    accepts a jump when it starts.
    Example: bench.outside(correct_clock()).check_returncode()
    """
    now = right_time_at_boot() + time.clock_gettime(time.CLOCK_BOOTTIME)
    return f"sudo date --set=@{now:.3f} && sudo systemctl restart chrony"


def load_fresh() -> None:
    """Restore web1 as the provider delivers it, with the right time."""
    bench.snapshot("load", "fresh")
    bench.outside(correct_clock()).check_returncode()
    bench.ssh(bench.PUBLIC, correct_clock()).check_returncode()


@pytest.fixture
def fresh_server() -> None:
    """web1 as the provider delivers it."""
    load_fresh()


@pytest.fixture(scope="module")
def shared_fresh_server() -> None:
    """The same, for tests that check nothing was changed."""
    load_fresh()


# Restarts at once, without ending programs or writing what is still in memory.
POWER_CUT = "sh -c 'echo b > /proc/sysrq-trigger'"


def restart_web1(how: str = "systemctl reboot") -> None:
    before = bench.as_root(BOOT_ID)
    bench.as_root(f"systemd-run --on-active=1s {how}")
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            if bench.as_root(BOOT_ID) != before:
                return
        except RuntimeError:
            continue
    pytest.fail("web1 did not come back through the tunnel within 120s of a restart")


def wait_for_websites() -> None:
    """Apps, databases and websites start by themselves, but later than SSH."""
    deadline = time.monotonic() + 120
    for page in ("blog.example.com/healthz", "shop.example.com/healthz"):
        while bench.fetch(f"https://{page}", "--fail").returncode != 0:
            if time.monotonic() > deadline:
                pytest.fail(f"{page} did not come back within 120s of a restart")
            time.sleep(2)


def wait_for_databases() -> None:
    """They can take longer than the websites, a minute or more on GitHub's machines."""
    deadline = time.monotonic() + 240
    while missing := bench.containers_not_ready():
        if time.monotonic() > deadline:
            pytest.fail(f"not ready within 240s of a restart: {missing}")
        time.sleep(2)


@pytest.fixture(scope="session")
def install(request: pytest.FixtureRequest) -> None:
    """Install once per test run, then restart, because some mistakes only show then."""
    if request.config.getoption("--reuse-install"):
        return
    load_fresh()
    result = bench.apply()
    bench.INSTALL_LOG.write_text(result.stdout)
    assert result.returncode == 0, result.stdout[-3000:]
    restart_web1()
    wait_for_websites()
    wait_for_databases()
    bench.snapshot("save", "installed")


def load(snapshot: str) -> None:
    """Restore both machines after an install, with the right time."""
    bench.snapshot("load", snapshot)
    # The storage first: web1 makes a late backup as soon as it knows the time.
    bench.outside(correct_clock()).check_returncode()
    bench.as_root(correct_clock())


@pytest.fixture
def installed_server(install: None) -> None:
    """web1 after bin/apply and a restart."""
    load("installed")


@pytest.fixture(scope="session")
def follow(install: None, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Let blog follow signed releases. Returns the config repo that says so."""
    load("installed")
    config = releases.follow_releases(tmp_path_factory.mktemp("following"))
    too_early = bench.apply("--tags", "apps", config=config)
    assert too_early.returncode != 0
    assert "push to its main branch first" in " ".join(too_early.stdout.split())
    # Otherwise not even an app that was given up could be removed.
    bench.as_root("docker compose --file /srv/apps/blog/compose.yml config --quiet")

    releases.publish(0, extra=releases.NEVER_ANSWERS)
    broken = bench.apply("--tags", "apps", config=config)
    assert broken.returncode != 0
    assert "App 'blog' did not start" in " ".join(broken.stdout.split())
    digest = releases.publish(1)
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    assert releases.running() == releases.running("mailer") == digest
    bench.snapshot("save", "following")
    return config


@pytest.fixture
def following_server(follow: Path) -> Path:
    """web1 with blog on its first release, commit1."""
    load("following")
    return follow


@pytest.fixture(scope="session")
def split(follow: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Give blog an A/B test and a staging copy. Returns the config repo that says so."""
    load("following")
    config = ab_tests.split_blog(follow, tmp_path_factory.mktemp("split"))
    releases.publish(2, tag="release-b")
    releases.publish(3, tag="staging")
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    bench.snapshot("save", "split")
    return config


@pytest.fixture
def split_server(split: Path) -> Path:
    """web1 with commit1 as version a, commit2 as version b, and commit3 on staging."""
    load("split")
    return split
