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


@pytest.fixture
def fresh_server() -> None:
    """web1 as the provider delivers it."""
    bench.snapshot("load", "fresh")


@pytest.fixture(scope="module")
def shared_fresh_server() -> None:
    """The same, for tests that check nothing was changed."""
    bench.snapshot("load", "fresh")


def restart_web1() -> None:
    before = bench.as_root(BOOT_ID)
    bench.as_root("systemd-run --on-active=1s systemctl reboot")
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            if bench.as_root(BOOT_ID) != before:
                return
        except RuntimeError:
            continue
    pytest.fail("web1 did not come back through the tunnel within 120s of a restart")


@pytest.fixture(scope="session")
def install(request: pytest.FixtureRequest) -> None:
    """Install once per test run, then restart, because some mistakes only show then."""
    if request.config.getoption("--reuse-install"):
        return
    bench.snapshot("load", "fresh")
    result = bench.apply()
    bench.INSTALL_LOG.write_text(result.stdout)
    assert result.returncode == 0, result.stdout[-3000:]
    restart_web1()
    bench.snapshot("save", "installed")


@pytest.fixture
def installed_server(install: None) -> None:
    """web1 after bin/apply and a restart."""
    bench.snapshot("load", "installed")
    # Its clock stood still in the snapshot. chrony only corrects a jump when it starts.
    bench.as_root("systemctl restart chrony")
