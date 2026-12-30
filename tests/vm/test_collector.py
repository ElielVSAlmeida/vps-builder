"""M1, M2, M4 to M7: what the server sends, what it never sends, and what the apps notice.

Needs the test machines: tests/vm/start
"""

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import bench
import pytest
import watched
from watched import wait_for

pytestmark = pytest.mark.usefixtures("installed_server")

BLOG = "https://blog.example.com"
# With the same rights and the same view of the disk as the collector has.
AS_COLLECTOR = (
    "nsenter --target $(systemctl show --property MainPID --value alloy) --mount "
    "setpriv --reuid alloy --regid alloy --groups "
    "$(id -g alloy),$(getent group systemd-journal vps-logs | cut -d: -f3 | paste -sd,) "
)
SECRETS = (
    "cat /srv/apps/blog/secrets/*",
    "ls /srv/apps",
    "cat /etc/alloy/token",
    "ls /etc/vps-backup",
    "ls /etc/vps-metrics",
    "cat /etc/wireguard/wg0.conf",
    "ls /var/lib/docker",
    "curl -s --unix-socket /run/docker.sock http://localhost/info",
)
STOP_EVERYTHING = "systemctl stop alloy vps-metrics 'run-vps\\x2dlogs.mount'"


def say(text: str, times: int = 1) -> None:
    """Let the app blog print something, as apps do."""
    asked = urlencode({"text": text, "times": times})
    assert bench.fetch(f"{BLOG}/say?{asked}", "--fail").returncode == 0


def new_mark() -> str:
    return f"mark-{time.time_ns()}"


def test_M4_lines_arrive_with_the_name_of_their_app() -> None:
    """An app cannot pretend to be another one, whatever it prints."""
    mark = new_mark()
    say(f'{mark} {{app="evil",server="other"}} é')
    asked = f'{{app="blog",container="web"}} |= "{mark}" |= "evil"'
    labels, _ = wait_for(lambda: watched.lines(asked), "line")[0]
    assert labels["server"] == "web1"
    assert not labels.keys() & {"filename", "stream", "job"}, "changes at every deploy"


def test_M4_one_search_shows_the_story_of_a_visit() -> None:
    page = f"{BLOG}/report?token=do-not-keep-this"
    answer = bench.fetch(page, *bench.AS_VISITOR)
    request_id = json.loads(answer.stdout)["request_id"]
    asked = f'{{app="blog"}} |= "{request_id}"'
    labels, line = wait_for(lambda: watched.lines(asked), "visit")[0]
    assert labels["container"] == "caddy"
    assert json.loads(line)["request"]["client_ip"] == bench.VISITOR
    assert not watched.lines('{container="caddy"} |= "do-not-keep-this"')


def test_M1_numbers_arrive_about_the_server_the_apps_and_their_visits() -> None:
    bench.fetch(f"{BLOG}/healthz")
    visits = 'web_requests_total{app="blog",status="2xx"}'
    assert "blog/web" in wait_for(lambda: watched.numbers(visits), "visit")
    healthy = 'vps_app_healthy{server="web1"}'
    both = {"blog/web": 1, "shop/web": 1}
    assert wait_for(lambda: watched.numbers(healthy), "app health") == both
    disk = 'node_filesystem_avail_bytes{mountpoint="/"}'
    for number in ("node_memory_MemAvailable_bytes", disk):
        assert len(watched.numbers(number)) == 1, number
    limits = watched.numbers('vps_container_memory_limit_bytes{app="blog"}')
    assert {"blog/web", "blog/mailer", "blog/postgres"} <= limits.keys()
    assert "_web/caddy" in watched.numbers("vps_container_running")
    sent = sum(watched.numbers('count({server="web1"})').values())
    print(f"{sent:.0f} different numbers")
    assert 100 < sent < 2000, f"{sent} numbers, and 10,000 are free for all servers"


def test_M1_errors_and_visitors_who_gave_up_are_counted() -> None:
    """Found on 2026-12-29: an app that hangs had no errors at all on the dashboards."""
    page = "https://shop.example.com/healthz"
    bench.as_root("docker pause app-shop-web-1")
    bench.fetch(page, "--max-time", "3")
    bench.as_root("docker unpause app-shop-web-1 && docker stop app-shop-web-1")
    bench.fetch(page)
    for status in ("gave_up", "5xx"):
        visits = f'web_requests_total{{app="shop",status="{status}"}}'
        assert wait_for(lambda: watched.numbers(visits), status)


def strange_logins() -> list[str]:
    """Without the first install, which had to come in before there was a tunnel."""
    found = watched.lines(f'{{event="strange_login"}} != " from {bench.VISITOR} "')
    return [line for _, line in found]


def test_M4_logins_arrive_and_a_strange_one_stands_out() -> None:
    known = '{unit="ssh.service"} |= "Accepted publickey for alice from 10.90.0.2"'
    assert wait_for(lambda: watched.lines(known), "login")
    assert strange_logins() == [], "the operator's own laptop is no stranger"
    said = "Accepted publickey for alice from 192.0.2.66 port 1 ssh2"
    bench.as_root(f"systemd-cat --identifier=sshd-session echo '{said}'")
    assert wait_for(strange_logins, "strange login") == [said]


def test_M4_a_noisy_program_hides_no_login() -> None:
    """Found on 2026-12-29: the whole server shared one limit, and a restart used it up."""
    # Longer than what is let through at once lasts, so the logins come when nothing is left.
    noise = "for _ in $(seq 120); do seq 50; sleep 0.1; done"
    bench.as_root(f"systemd-run --unit=noisy sh -c '{noise}'")
    time.sleep(6)
    said = [
        f"Accepted publickey for alice from 192.0.2.66 port {port} ssh2"
        for port in (1, 2, 3)
    ]
    for login in said:
        bench.as_root(f"systemd-cat --identifier=sshd-session echo '{login}'")
    wait_for(lambda: sorted(strange_logins()) == said, "sign of all three logins")
    lost = "loki_process_dropped_lines_by_label_total"
    noisy = f'{lost}{{label_value="noisy.service"}} > 0'
    assert wait_for(lambda: watched.numbers(noisy), "count of what was dropped")


def the_phone_gets_another_address(everyone: dict[str, Any]) -> None:
    everyone["people"][0]["devices"][1]["wireguard_address"] = "10.90.0.9"


def test_M1_a_device_from_the_quick_run_is_no_stranger(tmp_path: Path) -> None:
    """Found on 2026-12-29: only a complete run told the collector about new devices."""
    change = the_phone_gets_another_address
    config = bench.config_with(tmp_path, "group_vars/all.yml", change)
    applied = bench.apply("--tags", "access", config=config)
    assert applied.returncode == 0, applied.stdout[-3000:]
    said = "Accepted publickey for alice from {} port 1 ssh2"
    for address in ("10.90.0.9", "10.90.0.3"):
        words = said.format(address)
        bench.as_root(f"systemd-cat --identifier=sshd-session echo '{words}'")
    assert wait_for(strange_logins, "login") == [said.format("10.90.0.3")]


def test_M5_a_noisy_app_cannot_use_up_what_is_free_for_all() -> None:
    say("noise", times=20_000)
    lost = 'loki_process_dropped_lines_by_label_total{label_value="blog"} > 0'
    assert wait_for(lambda: watched.numbers(lost), "count of what was dropped")
    arrived = watched.count_lines('{app="blog",container="web"} |= "noise"')
    assert 1000 < arrived < 8000, arrived


def test_M6_the_apps_do_not_notice_when_monitoring_stops() -> None:
    bench.as_root(STOP_EVERYTHING)
    assert bench.fetch(f"{BLOG}/healthz", "--fail").returncode == 0
    bench.as_root("docker restart app-blog-web-1")
    again = ("--fail", "--retry", "20", "--retry-all-errors")
    assert bench.fetch(f"{BLOG}/healthz", *again).returncode == 0
    assert bench.containers_not_ready() == []


def test_M6_what_waits_for_grafana_arrives_later() -> None:
    mark = new_mark()
    bench.outside("sudo systemctl stop loki prometheus").check_returncode()
    say(mark)
    time.sleep(20)
    assert bench.as_root("systemctl is-active alloy").strip() == "active"
    bench.outside("sudo systemctl start loki prometheus").check_returncode()
    asked = f'{{app="blog"}} |= "{mark}"'
    wait_for(lambda: watched.lines(asked), "line from while it was away")


def test_M7_it_stays_within_its_memory() -> None:
    limit = bench.as_root("systemctl show --property MemoryMax --value alloy")
    assert int(limit) == 256 * 1024 * 1024
    say("noise", times=20_000)
    peak = int(bench.as_root("systemctl show --property MemoryPeak --value alloy"))
    print(f"peak {peak / 1e6:.0f} MB")
    assert bench.as_root("systemctl show --property NRestarts --value alloy") == "0\n"


def test_C2_a_broken_into_collector_finds_no_secrets() -> None:
    # With whole paths, as Docker tells them to the collector. It may not list the folder, so
    # with a * it would find nothing, and that would prove nothing.
    log = bench.as_root("ls -S /run/vps-logs/*/*-json.log | head -1").strip()
    readable = bench.as_root(f"{AS_COLLECTOR} cat {log} | wc -c")
    assert int(readable) > 0, "NOT TESTED: it cannot even read the logs"
    settings = Path(log).with_name("config.v2.json")
    bench.as_root(f"test -s {settings}")
    found = [
        secret
        for secret in (*SECRETS, f"cat {settings}")
        if "GOT-IN"
        in bench.as_root(f"{AS_COLLECTOR} {secret} 2>&1 && echo GOT-IN || true")
    ]
    assert found == []


def test_N8_a_broken_into_collector_reaches_no_app() -> None:
    blog = json.loads(bench.as_root("docker inspect app-blog-web-1"))[0]
    inside = blog["NetworkSettings"]["Networks"]["app-blog_edge"]["IPAddress"]
    visit = f"curl -s -m 4 -o /dev/null http://{inside}:8080/healthz"
    assert bench.as_root(f"{visit} && echo yes") == "yes\n", "NOT TESTED"
    join = "echo $$ > /sys/fs/cgroup/system.slice/alloy.service/cgroup.procs"
    said = bench.as_root(f"bash -c '{join}; {visit} && echo yes || echo no'")
    assert said == "no\n"
