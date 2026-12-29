"""P2 to P7, C5: a signed release arrives by itself, and a bad one takes itself back.

Needs the test machines: tests/vm/start
"""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bench
import pytest
import releases
import sample_apps
import yaml
from conftest import POWER_CUT, restart_web1

# One line per visit: the time, the answer, and how long it took.
VISIT = """end=$((SECONDS + {seconds})); while [ $SECONDS -lt $end ]; do
curl -s --cacert /etc/internet/ca.crt -o /dev/null --max-time 20 \
    -w '%{{http_code}} %{{time_total}}\\n' https://blog.example.com/healthz; sleep 0.1; done"""


def visits(seconds: int) -> list[tuple[str, float]]:
    lines = bench.outside(VISIT.format(seconds=seconds)).stdout.splitlines()
    return [(line.split()[0], float(line.split()[1])) for line in lines]


def last_copy_of_blog() -> str:
    """When its database was copied last, as the server remembers it."""
    listed = bench.as_root('vps-backup list | grep \'"part": "postgres"\' | tail -1')
    return listed.split('"last": "')[1].split('"')[0]


def test_P2_P4_a_release_arrives_by_itself_and_nobody_notices(
    following_server: Path,
) -> None:
    first, before = releases.running(), last_copy_of_blog()
    second = releases.build("commit2")
    releases.sign(second, 2)
    with ThreadPoolExecutor() as pool:
        seen = pool.submit(visits, 100)
        releases.move_tag("commit2")
        took = releases.wait_until_running(second, seconds=95)
        answers = seen.result()
    print(f"arrived after {took:.0f}s, slowest visit {max(t for _, t in answers)}s")
    assert {status for status, _ in answers} == {"200"}, "visitors saw an error"
    assert releases.running("mailer") == second, "the worker got another version"
    assert releases.remembered()["commit"] == "commit2"
    assert last_copy_of_blog() > before, "there was no backup before the deploy (P4)"

    passed = bench.verify("-k", "P2 or P4 or C5", config=following_server)
    assert passed.returncode == 0, passed.stdout[-3000:]
    check_that_apply_keeps_the_version(following_server, second)
    check_going_back(following_server, first, second)


def check_that_apply_keeps_the_version(config: Path, digest: str) -> None:
    """Also when a newer release arrives in the middle of it."""
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    assert "changed=0" in result.stdout, result.stdout[-3000:]
    assert releases.running() == digest


def check_going_back(config: Path, first: str, second: str) -> None:
    bench.as_root("systemctl start docker-cleanup.service")  # must keep it (R4)
    result = bench.run("bin/rollback", str(config), "web1", "blog")
    assert result.returncode == 0, result.stdout[-3000:]
    assert "blog runs commit commit1 again" in result.stdout
    assert releases.running() == releases.running("mailer") == first
    releases.look_now()
    assert releases.running() == first, "it went forward again by itself"
    assert releases.remembered()["problem"] is None, "the owner wanted this"

    again = bench.run("bin/rollback", str(config), "web1", "blog")
    assert again.returncode != 0
    assert "there is no older release on this server" in again.stdout
    releases.wait_until_running(releases.publish(3), seconds=95)


def test_P4_an_unhealthy_release_is_gone_within_2_minutes(
    following_server: Path,
) -> None:
    first = releases.running()
    bad = releases.publish(2, extra=releases.NEVER_ANSWERS)
    releases.wait_until_running(bad, seconds=95)
    took = releases.wait_until_running(first, seconds=120)
    print(f"back after {took:.0f}s")
    assert bench.fetch("https://blog.example.com/healthz", "--fail").returncode == 0
    releases.look_now()
    assert releases.running("mailer") == first
    reason = "web did not answer 200 at /healthz within 60 seconds"
    assert reason in releases.remembered()["problem"]
    assert reason in bench.as_root("journalctl -u vps-deploy --no-pager -o cat")

    since = "docker inspect --format '{{.State.StartedAt}}' app-blog-web-1"
    started = bench.as_root(since)
    time.sleep(65)  # the timer looks at least once
    assert bench.as_root(since) == started, "it was tried again"
    failed = bench.verify("-k", "P4", config=following_server)
    assert failed.returncode != 0, "the owner has to hear about it"
    releases.wait_until_running(releases.publish(3), seconds=95)
    releases.look_now()
    assert releases.remembered()["problem"] is None


def test_C5_what_the_owner_did_not_release_never_runs(following_server: Path) -> None:
    first = releases.running()
    bench.as_root("systemctl stop vps-deploy.timer")

    def refused(name: str, reason: str) -> None:
        releases.move_tag(name)
        releases.look_now()
        said = releases.remembered()["problem"] or "nothing"
        assert reason in said, f"about {name}, the server said: {said}"
        assert releases.running() == first, f"{name} runs"

    releases.build("unsigned")
    refused("unsigned", "no signatures found")
    # From here with its own digest: the server still knows what it said about the last.
    stranger = releases.build("stranger")
    releases.sign(stranger, 5, signer="stranger")
    refused("stranger", f"{stranger} is refused")
    shop = releases.build("shop")
    releases.sign(shop, 5, app="shop")
    refused("shop", f"{shop} is refused")
    staging = releases.build("staging")
    releases.sign(staging, 5, tag="staging")
    refused("staging", f"{staging} is refused")
    releases.sign(releases.build("old"), 1)
    refused("old", "release 1 is not newer than 1")

    good = releases.publish(6)
    releases.look_now()
    said = releases.remembered()["problem"]
    assert releases.running() == good, f"it would refuse everything: {said}"


def test_P4_a_power_cut_in_the_middle_ends_on_the_last_healthy_version(
    following_server: Path,
) -> None:
    first = releases.running()
    bad = releases.publish(2, extra=releases.NEVER_ANSWERS)
    releases.wait_until_running(bad, seconds=95)
    restart_web1(POWER_CUT)
    releases.wait_until_running(first, seconds=150)
    page = "https://blog.example.com/healthz"
    assert bench.fetch(page, "--fail", "--retry", "20").returncode == 0
    releases.wait_until_running(releases.publish(3), seconds=95)


OTHER_IMAGE = (
    f"cd /srv/apps/blog && IMAGE_WEB={sample_apps.IMAGE} "
    "docker compose up --detach --no-deps web"
)
STRANGERS_KEY = (
    f"openssl ec -in {releases.FOLDER}/stranger.pem -pubout 2>/dev/null "
    "| tee /etc/vps-deploy/keys/blog.pub"
)


@pytest.mark.parametrize(
    ("broken", "check"),
    [
        ("systemctl stop vps-deploy.timer", "test_P2_new_releases_are_looked_for"),
        ("systemctl disable vps-deploy.timer", "test_P2_new_releases_are_looked_for"),
        (OTHER_IMAGE, "test_P4_containers_run_the_version_that_the_server_chose"),
    ],
)
def test_H6_verify_reports_deploys_that_are_not_safe(
    following_server: Path, broken: str, check: str
) -> None:
    bench.as_root(broken)
    result = bench.verify("-k", check, config=following_server)
    assert f"FAILED verify/test_deploys.py::{check}" in result.stdout


def test_H6_verify_reports_a_release_that_the_owner_did_not_sign(
    following_server: Path, tmp_path: Path
) -> None:
    """The key in the config repo counts, also when someone replaced the server's."""
    key = bench.as_root(STRANGERS_KEY)
    config = tmp_path / "config"
    bench.run("cp", "-r", str(following_server), str(config)).check_returncode()
    file = config / "apps/web1/blog.yml"
    app = yaml.safe_load(file.read_text())
    app["release"]["key"] = key
    file.write_text(yaml.safe_dump(app))
    check = "test_C5_every_running_release_is_signed"
    assert (
        f"FAILED verify/test_deploys.py::{check}"
        in bench.verify("-k", check, config=config).stdout
    )
    assert bench.verify("-k", check, config=following_server).returncode == 0
