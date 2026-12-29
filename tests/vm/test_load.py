"""R5: how many visits the smallest supported server can take, and the target of the PRD.

A visit is one page and one change in the database. web1 has 2 processors, like the smallest
supported server, but only 3 GB of memory. The results go to .test-vm/load.json.

Needs the test machines: tests/vm/start
"""

import json
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

import bench
import pytest

VEGETA = "https://github.com/tsenart/vegeta/releases/download/v12.13.0/vegeta_12.13.0_linux_amd64.tar.gz"
VEGETA_SHA256 = "e8759ce45c14e18374bdccd3ba6068197bc3a9f9b7e484db3837f701b9d12e61"
INSTALL = f"""set -e; cd /tmp
curl -fsSL -o vegeta.tar.gz {VEGETA}
echo '{VEGETA_SHA256}  vegeta.tar.gz' | sha256sum --check --quiet
sudo tar -xzf vegeta.tar.gz -C /usr/local/bin vegeta"""
# Straight to the server as Cloudflare, so that only the server is measured.
ASK = """echo 'GET https://{site}/healthz' | sudo vegeta attack -rate={rate} \
    -duration={seconds}s -timeout=10s -laddr=192.0.2.21 -root-certs=/etc/internet/ca.crt \
    -cert=/etc/internet/zone.crt -key=/etc/internet/zone.key \
    -connect-to={site}:443:{server}:443 | vegeta report -type=json"""
PGBENCH = "docker exec app-blog-postgres-1 pgbench --username=app"
# Like an app that hangs in a loop. Even 800 visits a second did not keep blog busy.
USE_ALL_PROCESSORS = """for _ in 1 2 3 4; do
    docker exec --detach app-blog-web-1 timeout 40 python3 -c 'while True: pass'
done"""

TARGET_RATE, TARGET_MS = 50, 300  # PRD, section 3
RATES = (50, 100, 200, 400, 800)
TOO_SLOW_MS = 500


@dataclass(frozen=True)
class Load:
    """What visitors noticed. 95 of 100 pages took no longer than page_ms."""

    processors: float  # what the app may use
    rate: int  # visits a second
    page_ms: float
    answered: float  # 1.0 is all of them
    change_ms: float  # the average in the database

    @property
    def is_fine(self) -> bool:
        return self.answered == 1.0 and self.page_ms < TOO_SLOW_MS


def ask_for_pages(site: str, rate: int, seconds: int) -> tuple[float, float]:
    """The slowest of the fastest 95%, in milliseconds, and how many were answered."""
    script = ASK.format(site=site, rate=rate, seconds=seconds, server=bench.PUBLIC)
    answer = bench.outside(script)
    assert answer.returncode == 0, answer.stderr
    report = json.loads(answer.stdout)
    return report["latencies"]["95th"] / 1e6, report["success"]


def change_database(rate: int, seconds: int) -> float:
    options = (
        f"--no-vacuum --client=8 --rate={rate} --time={seconds} --skip-some-updates"
    )
    shown = bench.as_root(f"{PGBENCH} {options} app 2>&1")
    found = re.search(r"latency average = ([\d.]+) ms", shown)
    assert found, shown
    return float(found[1])


def visit(processors: float, rate: int, seconds: int = 20) -> Load:
    with ThreadPoolExecutor() as both:
        pages = both.submit(ask_for_pages, "blog.example.com", rate, seconds)
        changes = both.submit(change_database, rate, seconds)
        page_ms, answered = pages.result()
        return Load(processors, rate, page_ms, answered, changes.result())


def climb(processors: float) -> Iterator[Load]:
    """More and more visits, until they become too slow."""
    bench.as_root(f"docker update --cpus {processors} app-blog-web-1")
    for rate in RATES:
        load = visit(processors, rate)
        yield load
        if not load.is_fine:
            return


@pytest.fixture
def loaded_server(installed_server: None) -> None:
    bench.outside(INSTALL).check_returncode()
    bench.as_root(f"{PGBENCH} --initialize --scale=5 app >/dev/null 2>&1")


@pytest.mark.usefixtures("loaded_server")
def test_R5_visits_that_the_smallest_server_can_take() -> None:
    target = visit(processors=0.5, rate=TARGET_RATE, seconds=60)
    assert target.answered == 1.0, target
    assert target.page_ms < TARGET_MS, target

    results = [target, *climb(0.5), *climb(2)]
    (bench.BENCH / "load.json").write_text(
        json.dumps([asdict(load) for load in results], indent=1)
    )
    print(*results, sep="\n")

    restarts = "docker ps -aq | xargs docker inspect --format '{{.RestartCount}}'"
    assert set(bench.as_root(restarts).split()) == {"0"}, "too much load broke an app"
    assert bench.containers_not_ready() == []


@pytest.mark.usefixtures("loaded_server")
def test_R1_a_busy_app_does_not_slow_down_the_others() -> None:
    bench.as_root(USE_ALL_PROCESSORS)
    with ThreadPoolExecutor() as both:
        busy = both.submit(ask_for_pages, "blog.example.com", 100, 20)
        page_ms, answered = ask_for_pages("shop.example.com", rate=5, seconds=20)
        blog_ms, _ = busy.result()
    assert blog_ms > TOO_SLOW_MS, f"NOT TESTED: blog only took {blog_ms:.0f} ms"
    assert answered == 1.0, "shop did not answer while blog was busy"
    assert page_ms < TOO_SLOW_MS, f"shop took {page_ms:.0f} ms while blog was busy"
