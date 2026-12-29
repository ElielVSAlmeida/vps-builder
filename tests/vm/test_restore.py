"""B5: data that was lost comes back, and a restore that goes wrong changes nothing.

Needs the test machines: tests/vm/start
"""

import secrets
import shlex
import time
from pathlib import Path

import bench
import pytest

BLOG = "/srv/apps/blog"
SQL = "docker exec app-blog-postgres-1 psql --quiet --no-align --tuples-only --username=app"
REDIS = (
    "docker exec app-blog-redis-1 sh -c 'export "
    'REDISCLI_AUTH="$(cat /run/secrets/redis_password)"; redis-cli "$@"\' redis'
)
CLICKHOUSE = (
    "docker exec app-blog-clickhouse-1 bash -c 'export CLICKHOUSE_USER=app "
    'CLICKHOUSE_PASSWORD="$(cat /run/secrets/clickhouse_password)"; '
    'clickhouse-client --query "$1"\' clickhouse'
)


def write(value: str) -> None:
    """Put the same value in every place where blog keeps data."""
    bench.as_root(f"""set -e
        {SQL} --command "CREATE TABLE IF NOT EXISTS notes (text text); TRUNCATE notes;
          INSERT INTO notes VALUES ('{value}')"
        {REDIS} set note {value}
        {CLICKHOUSE} "CREATE OR REPLACE TABLE notes ENGINE = MergeTree ORDER BY text AS
          SELECT '{value}' AS text"
        echo {value} > {BLOG}/data/app/data/note
        chown --reference={BLOG}/data/app/data {BLOG}/data/app/data/note""")


def destroy() -> None:
    bench.as_root(f"""set -e
        {SQL} --command "DROP TABLE notes"
        {REDIS} del note
        {CLICKHOUSE} "DROP TABLE notes SYNC"
        rm {BLOG}/data/app/data/note""")


def read() -> list[str]:
    """What each place has now: PostgreSQL, Redis, ClickHouse and the files."""
    shown = bench.as_root(
        f"""{SQL} --command "SELECT text FROM notes" 2>/dev/null || echo gone
        {REDIS} get note
        {CLICKHOUSE} "SELECT text FROM notes" 2>/dev/null || echo gone
        cat {BLOG}/data/app/data/note 2>/dev/null || echo gone"""
    )
    return shown.splitlines()


def copy_now() -> str:
    """Copy blog, and return a time at which that copy was the newest.

    The timer has to stop, or it could copy what a test breaks afterwards.
    """
    bench.as_root("systemctl stop vps-backup.timer vps-backup.service")
    bench.as_root("vps-backup copy blog")
    time.sleep(1)
    return bench.as_root("date --iso-8601=seconds").strip()


def restore(config: Path = bench.CONFIG) -> bench.Result:
    return bench.run("bin/restore", str(config), "web1", "blog", "--yes")


def folders() -> list[str]:
    return bench.as_root(f"ls {BLOG} | grep ^data").splitlines()


@pytest.mark.usefixtures("installed_server")
def test_B5_everything_that_was_deleted_comes_back(tmp_path: Path) -> None:
    """With another database password than at the time of the copy, as after a leak (S4)."""
    write("first")
    then = copy_now()
    write("second")
    copy_now()
    destroy()
    assert "second" not in read()

    changed = tmp_path / "config"
    bench.run("cp", "-r", str(bench.CONFIG), str(changed)).check_returncode()
    another = secrets.token_hex(24)
    bench.set_secret(changed, "postgres_password", another, bench.BLOG_SECRETS)
    result = restore(config=changed)
    assert result.returncode == 0, result.stdout[-3000:]
    assert read() == ["second"] * 4
    assert bench.fetch("https://blog.example.com/healthz", "--fail").returncode == 0

    bench.as_root(f"vps-backup restore blog --at {then}")
    assert read() == ["first"] * 4, "an older time was asked for"

    kept = [name for name in folders() if name.startswith("data-before-")]
    assert len(kept) == 2, "the data from before each restore stays"
    owners = "stat -c %u:%g:%a"
    old, new = f"{BLOG}/{kept[0]}", f"{BLOG}/data"
    for place in ("postgres", "redis", "clickhouse", "app", "app/data"):
        shown = bench.as_root(f"{owners} {old}/{place} {new}/{place}").splitlines()
        assert shown[0] == shown[1], place
    bench.as_root("vps-backup copy blog")


@pytest.mark.usefixtures("installed_server")
def test_B5_a_restore_that_fails_leaves_the_app_as_it_was() -> None:
    write("first")
    copy_now()
    write("second")
    broken = "import json; from pathlib import Path; "
    broken += "file = Path('/etc/vps-backup/settings.json'); "
    broken += "values = json.loads(file.read_text()); "
    broken += "blog = next(a for a in values['apps'] if a['name'] == 'blog'); "
    broken += "blog['databases'][-1]['load'] = ['sh', '-c', 'cat >&2; exit 1']; "
    broken += "file.write_text(json.dumps(values))"
    bench.as_root(f"python3 -c {shlex.quote(broken)}")

    result = restore()
    assert result.returncode != 0
    said = result.stdout + result.stderr
    assert "The app has the data from before the restore" in said
    assert read() == ["second"] * 4
    assert folders() == ["data"]
    assert bench.fetch("https://blog.example.com/healthz", "--fail").returncode == 0


@pytest.mark.usefixtures("installed_server")
def test_B1_data_of_a_restore_that_was_cut_off_is_not_used() -> None:
    """Half of the data would become the newest backup, or visitors would add to it."""
    write("first")
    copy_now()
    bench.as_root(f"mv {BLOG}/data {BLOG}/data-being-replaced; mkdir {BLOG}/data")
    answer = bench.as_root("vps-backup copy blog || true")
    assert "a restore of this app was cut off" in answer
    result = bench.apply("--tags", "apps")
    assert result.returncode != 0
    assert "A restore of blog was cut off" in result.stdout

    bench.as_root("vps-backup restore blog && vps-backup copy blog")
    assert read() == ["first"] * 4
