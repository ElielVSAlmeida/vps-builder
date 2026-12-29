"""D7, W1, W2, N5: what visitors of the two test apps get, and what strangers do not.

Needs the test machines: tests/vm/start
"""

import json
import shlex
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


@pytest.mark.parametrize("name", ["blog.example.com ", " blog.example.com", ""])
def test_N5_odd_name_does_not_get_around_the_certificate(name: str) -> None:
    """Caddy found the site for a name with spaces, but asked it for no certificate."""
    request = (
        "GET /healthz HTTP/1.1\r\nHost: blog.example.com\r\nConnection: close\r\n\r\n"
    )
    connect = "sudo timeout 8 openssl s_client -quiet -bind 192.0.2.21"
    named = f"-servername {shlex.quote(name)}" if name else "-noservername"
    result = bench.outside(
        f"printf {shlex.quote(request)} | {connect} -connect {bench.PUBLIC}:443 {named}"
    )
    assert "HTTP/1.1" not in result.stdout, result.stdout
    assert "alert" in result.stderr, f"NOT TESTED: {result.stderr}"


def test_N5_visitor_cannot_choose_what_the_app_sees() -> None:
    """As if Cloudflare passed on everything that a visitor made up.

    Only CF-Connecting-IP is Cloudflare's own word for who is visiting.
    """
    sent = {
        "CF-Connecting-IP": "192.0.2.77",
        "X-Forwarded-For": "192.0.2.66",
        "X-Forwarded-Host": "evil.example.com",
        "X-Forwarded-Proto": "http",
    }
    headers = " ".join(f"-H '{name}: {value}'" for name, value in sent.items())
    curl = f"sudo curl -sk -m 20 --interface 192.0.2.21 {OUR_ZONE} {headers}"
    page = TO_BLOG.replace("/healthz", "/report")
    seen = json.loads(bench.outside(f"{curl} {page}").stdout)
    assert seen["visitor"] == "192.0.2.77"
    assert seen["site"] == "https://blog.example.com"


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


def test_P4_a_page_that_crashes_the_app_is_asked_for_once() -> None:
    """The web server only tries again while nothing answers, as during a deploy.

    It used to ask 150 times, so one visit could keep an app down.
    """
    assert status(f"{BLOG}/crash") == "502"
    assert report()["crashes"] == 1


def ask_for_certificates_at_a_wrong_address(server: dict[str, Any]) -> None:
    server["web_acme_directory"] = "two words"


def test_W1_a_mistake_never_replaces_websites_that_work(tmp_path: Path) -> None:
    """The running web server would refuse it, but not survive its next restart."""
    config = bench.config_with(
        tmp_path, "host_vars/web1/main.yml", ask_for_certificates_at_a_wrong_address
    )
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode != 0
    assert "Check the description of the websites" in result.stdout
    bench.as_root("docker restart web-caddy-1")
    assert bench.fetch(f"{BLOG}/healthz", "--fail", "--retry", "10").returncode == 0


def use_direct_mode(server: dict[str, Any]) -> None:
    server["web_mode"] = "direct"
    del server["cloudflare_client_ca"]


def test_D8_direct_mode_lets_everyone_in(tmp_path: Path) -> None:
    config = bench.config_with(tmp_path, "host_vars/web1/main.yml", use_direct_mode)
    shop = config / "apps/web1/shop.yml"
    shop.write_text(shop.read_text().replace("shop.example.com", "direct.example.com"))
    # Without "access", because the firewall for containers has to follow every such run.
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    answer = bench.fetch("https://direct.example.com/report")
    assert json.loads(answer.stdout)["visitor"] == "192.0.2.20", answer.stderr
    over_ipv6 = f"--resolve direct.example.com:443:[{bench.PUBLIC_IPV6}]"
    answer = bench.fetch("https://direct.example.com/report", *over_ipv6.split())
    assert json.loads(answer.stdout)["visitor"] == "2001:db8::20", answer.stderr
    checks = bench.verify("-k", "test_web or N1 or N5", config=config)
    assert checks.returncode == 0, checks.stdout[-3000:]
