"""Machine states to start from. Each test gets its own copy, whatever ran before."""

import time

import bench
import pytest

BOOT_ID = "cat /proc/sys/kernel/random/boot_id"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--reuse-install",
        action="store_true",
        help="use the server that the last test run installed, which saves minutes",
    )


# Clocks stand still in a snapshot. Ubuntu refuses package lists that are newer than the
# clock, and the storage refuses requests that are 15 minutes off. chrony only corrects a
# jump when it starts. Then wait up to 30 seconds for it.
CORRECT_CLOCK = "sudo systemctl restart chrony && chronyc waitsync 30 0 0 1"


def load_fresh() -> None:
    """Restore web1 as the provider delivers it, with the right time."""
    bench.snapshot("load", "fresh")
    bench.ssh(bench.PUBLIC, CORRECT_CLOCK).check_returncode()
    bench.outside(CORRECT_CLOCK).check_returncode()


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


@pytest.fixture
def installed_server(install: None) -> None:
    """web1 after bin/apply and a restart."""
    bench.snapshot("load", "installed")
    bench.as_root(CORRECT_CLOCK)
    bench.outside(CORRECT_CLOCK).check_returncode()
