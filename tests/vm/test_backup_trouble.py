"""B1: copies go on by themselves after a power cut, or when the storage was away.

Needs the test machines: tests/vm/start
"""

import bench
import pytest
from conftest import POWER_CUT, restart_web1, wait_for_databases, wait_for_websites
from test_verify_catches_backups import RESTIC

pytestmark = pytest.mark.usefixtures("installed_server")

UNIT = "vps-backup.service"
SHORT_LIMIT = f"/run/systemd/system/{UNIT}.d"


def stop_copies() -> None:
    bench.as_root(f"systemctl stop vps-backup.timer {UNIT}")


def assert_copies_work() -> None:
    bench.as_root(f"systemctl start {UNIT} vps-backup.timer")
    result = bench.verify("-k", "test_backup")
    assert result.returncode == 0, result.stdout[-3000:]


def test_B1_copies_go_on_after_a_power_cut() -> None:
    """It cuts off a copy, whose lock stays in the storage."""
    stop_copies()
    endless = f"{RESTIC} backup --stdin-from-command -- sleep 600"
    bench.as_root(f"systemd-run --unit=cut-off {endless}")
    locked = f"""until [ -n "$({RESTIC} list locks)" ]; do sleep 1; done"""
    bench.as_root(f"export SECONDS=0; {locked}")
    restart_web1(POWER_CUT)
    wait_for_websites()
    wait_for_databases()
    assert bench.as_root(f"{RESTIC} list locks").strip(), "NOT TESTED: no lock is left"

    assert_copies_work()
    bench.as_root("vps-backup clean")  # the only command that a lock keeps out


def test_B1_data_outside_the_database_app_is_not_left_out_silently() -> None:
    """An address that ends in /postgres works too, but that database is not copied."""
    stop_copies()
    table = "CREATE TABLE stray (number int)"
    psql = "docker exec app-blog-postgres-1 psql --username=app --dbname=postgres"
    bench.as_root(f'{psql} --command="{table}"')
    answer = bench.as_root("vps-backup copy blog || true")
    assert "only the database and user 'app' can be copied" in answer
    assert "postgres.stray" in answer


def test_B1_storage_that_is_away_does_not_stop_the_apps() -> None:
    """restic would wait for hours. The unit's limit ends it, and the next run works."""
    stop_copies()
    limit = bench.as_root(f"systemctl show --property TimeoutStartUSec {UNIT}")
    assert limit == "TimeoutStartUSec=15min\n"
    bench.as_root(
        f"mkdir -p {SHORT_LIMIT} && printf '[Service]\\nTimeoutStartSec=20s\\n'"
        f" > {SHORT_LIMIT}/short.conf && systemctl daemon-reload"
    )
    bench.outside("sudo systemctl stop storage.service").check_returncode()

    state = bench.as_root(f"systemctl start {UNIT} || systemctl is-failed {UNIT}")
    assert state == "failed\n"
    # The hourly upload of the logs may hang too. It has its own service, limit and lock.
    of_apps = "pgrep --list-full restic | grep --invert-match -e '--tag archive'"
    assert bench.as_root(f"{of_apps} || echo none") == "none\n"
    for page in ("blog.example.com/healthz", "shop.example.com/healthz"):
        assert bench.fetch(f"https://{page}", "--fail").returncode == 0

    bench.outside("sudo systemctl start storage.service").check_returncode()
    assert_copies_work()
