"""B5: the monthly rehearsal passes with good copies, and names each bad one.

Needs the test machines: tests/vm/start
"""

import json
import shlex

import bench
import pytest
import sample_apps
from test_restore import copy_now, folders, read, write

pytestmark = pytest.mark.usefixtures("installed_server")

ADAPTORS = sample_apps.adaptors()
UNIT = "vps-backup-rehearse.service"

# The program's own settings, for a copy that it would never make itself.
RESTIC = """python3 - <<'PYTHON'
import json, os, subprocess
settings = json.load(open("/etc/vps-backup/settings.json"))["environment"]
def restic(*words, **options):
    command = ["restic", "--quiet", *words]
    environment = {**os.environ, **settings}
    return subprocess.run(command, env=environment, check=True, **options)
def replace(part, change):
    name, tags = f"blog-{part}", f"app=blog,part={part}"
    good = restic("dump", "--tag", tags, "latest", f"/{name}", capture_output=True)
    source = ["--stdin", "--stdin-filename", name]
    restic("backup", "--tag", tags, *source, input=change(good.stdout))
"""


def leftovers() -> str:
    return bench.as_root(
        "docker ps --all --quiet --filter name=rehearsal; ls /var/lib/vps-backup"
    )


def test_B5_good_copies_pass_and_nothing_is_left_behind() -> None:
    """Started the way its timer does, because the unit may write to few places."""
    write("live")
    copy_now()
    log = bench.as_root(
        f"systemctl start {UNIT} || true; journalctl --unit {UNIT} --output cat"
    )
    shown = map(json.loads, bench.as_root("vps-backup rehearsals").splitlines())
    results = {result["app"]: result for result in shown}
    assert results["blog"]["time"] and not results["blog"]["problem"], log
    assert leftovers() == "state.json\n"
    assert read() == ["live"] * 4
    assert folders() == ["data"]


def test_B5_a_rehearsal_that_takes_too_long_leaves_nothing_behind() -> None:
    """systemd stops it. A copy of a large database would fill the disk for a month."""
    copy_now()
    started = '[ -n "$(docker ps --quiet --filter name=rehearsal)" ]'
    bench.as_root(f"""systemctl start --no-block {UNIT}
        for try in $(seq 300); do {started} && exit 0; sleep 0.2; done; exit 1""")
    bench.as_root(f"systemctl stop {UNIT}")
    assert leftovers() == "state.json\n"


@pytest.mark.parametrize("name", ADAPTORS)
def test_B5_a_database_that_does_not_answer_does_not_count_as_empty(name: str) -> None:
    """Otherwise nothing is expected of its copy, and an empty one passes."""
    settings = json.loads(bench.as_root("cat /etc/vps-backup/settings.json"))
    blog = next(app for app in settings["apps"] if app["name"] == "blog")
    database = next(entry for entry in blog["databases"] if entry["name"] == name)
    # The same container, in which only the count runs and not the database.
    alone = (
        "docker compose --file /srv/apps/blog/compose.yml run --rm --no-deps --no-TTY"
    )
    count = shlex.join(database["contents"])
    shown = bench.as_root(f"{alone} {name} {count} 2>&1 && echo PASSED || true")
    assert "PASSED" not in shown, shown


def test_B5_each_copy_that_cannot_be_restored_is_named() -> None:
    write("live")
    copy_now()
    half = "lambda copy: copy[: len(copy) // 2]"
    bench.as_root(f"""{RESTIC}
replace("postgres", lambda copy: b"-- loads without an error, but has no tables")
replace("redis", {half})
replace("clickhouse", {half})
PYTHON""")
    answer = json.loads(bench.as_root("vps-backup rehearse blog || true"))
    assert "blog/postgres: the restored copy is empty" in answer["problem"]
    assert "blog/redis: loading failed" in answer["problem"]
    assert "blog/clickhouse: loading failed" in answer["problem"]
    assert leftovers() == "state.json\n"

    result = bench.verify("-k", "B5")
    assert result.returncode != 0, "NOT NOTICED"
    assert "the restored copy is empty" in result.stdout
