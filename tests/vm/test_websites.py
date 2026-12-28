"""D7, W1, W2, N5: what visitors of the two test apps get, and what strangers do not.

Needs the test machines: tests/vm/start
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import bench
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")

BLOG = "https://blog.example.com"
# curl from the addresses that web1 takes for Cloudflare's, without going through it.
AS_CLOUDFLARE = (
    "sudo curl -sk -m 8 --interface 192.0.2.21 -o /dev/null -w '%{http_code}'"
)
OUR_ZONE = "--cert /etc/internet/zone.crt --key /etc/internet/zone.key"
TO_BLOG = f"--resolve blog.example.com:443:{bench.PUBLIC} {BLOG}/healthz"
NO_ANSWER = "000"


def report(*reach: str) -> dict[str, Any]:
    """What the blog says about itself. Example: report("postgres:5432")["reaches"]"""
    query = "&".join(f"reach={target}" for target in reach)
    result = bench.fetch(f"{BLOG}/report?{query}")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def status(url: str, *options: str) -> str:
    return bench.fetch(url, "-o", "/dev/null", "-w", "%{http_code}", *options).stdout


def test_N5_only_our_own_cloudflare_zone_gets_in() -> None:
    """The last two hide the name of the site until they are connected."""
    host = "-H 'Host: blog.example.com'"
    unknown = f"--resolve other.example.com:443:{bench.PUBLIC} https://other.example.com/healthz"
    tries = {
        "our zone": f"{OUR_ZONE} {TO_BLOG}",
        "another customer": TO_BLOG,
        "another customer, without a name": f"{host} https://{bench.PUBLIC}/healthz",
        "another customer, with another name": f"{host} {unknown}",
    }
    got = {
        who: bench.outside(f"{AS_CLOUDFLARE} {how}").stdout
        for who, how in tries.items()
    }
    assert got.pop("our zone") == "200"
    assert set(got.values()) == {NO_ANSWER}, got


def test_N5_visitor_cannot_choose_the_address_that_the_app_sees() -> None:
    """The stand-in for Cloudflare is visited from its own machine."""
    result = bench.fetch(f"{BLOG}/report", "-H", "X-Forwarded-For: 203.0.113.9")
    assert json.loads(result.stdout)["visitor"] == "127.0.0.1"


def test_W2_upload_limit_of_each_app_is_kept() -> None:
    """The blog allows 1 MB, and the shop has the default of 10 MB."""
    make = "head -c 2000000 /dev/zero > /tmp/upload"
    bench.outside(make).check_returncode()
    upload = ("--data-binary", "@/tmp/upload")
    assert status(f"{BLOG}/", *upload) == "413"
    assert status("https://shop.example.com/", *upload) == "200"


def test_W2_response_timeout_of_each_app_is_kept() -> None:
    """The blog has 30 seconds to answer, and the shop has the default of 60.

    Both get 36 seconds of work: 12 addresses that never answer, for 3 seconds each.
    """
    slow = "/report?" + "&".join(f"reach=10.90.0.99:{port}" for port in range(1, 13))
    sites = (BLOG, "https://shop.example.com")
    with ThreadPoolExecutor() as at_once:
        assert list(at_once.map(lambda site: status(site + slow), sites)) == [
            "504",
            "200",
        ]


def use_direct_mode(server: dict[str, Any]) -> None:
    server["web_mode"] = "direct"
    del server["cloudflare_client_ca"]


def test_D8_direct_mode_lets_everyone_in(tmp_path: Path) -> None:
    config = bench.config_with(tmp_path, "host_vars/web1/main.yml", use_direct_mode)
    shop = config / "apps/web1/shop.yml"
    shop.write_text(shop.read_text().replace("shop.example.com", "direct.example.com"))
    result = bench.apply("--tags", "access,apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    answer = bench.fetch("https://direct.example.com/report")
    assert json.loads(answer.stdout)["visitor"] == "192.0.2.20", answer.stderr
    over_ipv6 = f"--resolve direct.example.com:443:[{bench.PUBLIC_IPV6}]"
    answer = bench.fetch("https://direct.example.com/report", *over_ipv6.split())
    assert json.loads(answer.stdout)["visitor"] == "2001:db8::20", answer.stderr
    checks = bench.verify("-k", "test_web or N1 or N5", config=config)
    assert checks.returncode == 0, checks.stdout[-3000:]
