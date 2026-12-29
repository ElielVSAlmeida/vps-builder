"""M1, M3, M6, M8: every kind of trouble ends up as an email of the owner.

Needs the test machines: tests/vm/start
"""

import json
import re
import shlex
from pathlib import Path
from typing import Any

import bench
import pytest
import releases
import watched
import yaml
from conftest import load
from test_collector import say
from test_verify_catches_monitoring import ADMIN
from watched import wait_for

MAILBOX = "http://127.0.0.1:8025/api/v1"
CHECKS = "https://localhost:2300/checks/api/v1/check"
RULES = "http://127.0.0.1:3000/api/v1/provisioning/alert-rules"
ALERT_FILES = bench.PROJECT / "roles/grafana/files/alerts"
# A minute until the number arrives, 2 to 6 until the alert starts, a minute until Grafana
# looks again, 30 seconds in which others can join, and a minute for new settings.
PATIENCE = 720

# What each email has to say. The server's name is in every subject.
TROUBLE = {
    "Site down": "https://gone.example.com/ of shop on web1",
    "Site down for longer": "https://nowhere.example.com/ of shop on web1",
    "App not healthy": "shop on web1 does not answer 200",
    "Container restarts": "The container mailer of blog on web1",
    "App short of memory": "The container web of blog on web1 uses",
    "Failed deploy": 'The newest "release" of blog was refused on web1',
    "Backup late": "The newest copy of blog (redis) on web1 is 12",
    "Never backed up": "There is no copy of blog (postgres) on web1",
    "Restore test failed": "could not load the backup of blog on web1",
    "Long-term copy late": 'the step "upload" last worked 7 hours ago',
    "Log lines left out": "blog on web1 wrote more than",
    "Strange login": "Someone logged in to web1",
    "Failed logins": "logins to web1 failed within 10 minutes",
    "Wrong passwords in a row": "typed 3 wrong passwords in a row as alice",
    "Failed sudo": "sudo on web1 ended with a wrong password",
    "Disk almost full": "on web1 is 8",
    "Server short of memory": "web1 has been using its disk as memory",
    "Certificate expires": "The certificate of shop.example.com on web1 expires in 5 days",
    "Token or key expires": "The cloudflare certificate of web1 expires in 5 days",
}
TRIED_ALONE = {"Still working", "Numbers missing", "Logs missing", "No data"}
PANELS = {
    f"{file.stem}: {panel['title']}": panel
    for file in sorted((bench.PROJECT / "roles/grafana/files/dashboards").glob("*.yml"))
    for row in yaml.safe_load(file.read_text())["rows"]
    for panel in row
}
# What Grafana puts in a question as long as the owner chooses nothing.
NOTHING_CHOSEN = {"$server": "(web1)", "$app": "(blog|shop)", "$search": ""}
# These wait for 10 minutes to an hour before they count. That Grafana waits is tried with
# the others.
IMPATIENT = (
    "vps-never-backed-up",
    "vps-certificate-expires",
    "vps-server-short-of-memory",
    "vps-numbers-missing",
)

CRASH = """for _ in 1 2 3 4; do
    kill -9 "$(docker inspect --format '{{.State.Pid}}' app-blog-mailer-1)"; sleep 5
done"""
# /tmp is in memory, and counts. The limit is 64 MB.
FILL_MEMORY = "docker exec app-blog-web-1 dd if=/dev/zero of=/tmp/filler bs=1M count=60"
# As the program that copies would remember it.
FORGET_COPIES = """systemctl stop vps-backup.timer vps-backup.service
python3 - <<'EDIT'
import json, pathlib
from datetime import UTC, datetime, timedelta
file = pathlib.Path("/var/lib/vps-backup/state.json")
known = json.loads(file.read_text())
del known["last_copies"]["blog/postgres"]
now = datetime.now(UTC)
known["last_copies"]["blog/redis"] = (now - timedelta(minutes=120)).isoformat()
known["rehearsals"] = {"blog": {"time": now.isoformat(), "problem": "postgres is empty"}}
file.write_text(json.dumps(known))
EDIT
systemctl stop vps-archive-upload.timer
touch --date='7 hours ago' /var/lib/vps-archive/uploaded"""
# Next to the real one, which the web server goes on using. The newest one counts.
SHORT_CERTIFICATES = """folder=/srv/caddy/data/caddy/certificates/test/shop.example.com
mkdir -p "$folder"
openssl req -x509 -newkey ed25519 -nodes -days 5 -subj /CN=short -keyout /dev/null \
    -out "$folder/shop.example.com.crt" 2>/dev/null
cat "$folder/shop.example.com.crt" > /srv/caddy/config/cloudflare.pem"""
SHORT_ONE_IS_KNOWN = (
    'vps_expires_seconds{what="shop.example.com"} - time() < 5.1 * 86400'
)
# Uses 200 MB, of which 64 fit in memory, and reads them again and again.
HUNGRY = """systemd-run --unit=hungry --property=MemoryHigh=64M python3 -c '
import random, time
held = bytearray(200_000_000)
while True:
    for _ in range(100):
        held[random.randrange(len(held))] = 1
    time.sleep(0.05)'"""
# Takes the space without writing anything there.
FILL_DISK = """read -r size used < <(df -B1 --output=size,used / | tail -1)
fallocate --length $((size * 85 / 100 - used)) /var/tmp/filler"""
STRANGE_LOGIN = """systemd-cat --identifier=sshd-session \
    echo 'Accepted publickey for alice from 192.0.2.66 port 1 ssh2'"""
# Slowly, because the server shuts out who fails often, and we use the same tunnel.
FAILED_LOGINS = f"""for _ in 1 2 3 4 5 6; do
    ssh -o BatchMode=yes -o StrictHostKeyChecking=no stranger@{bench.TUNNEL} true; sleep 7
done; true"""
# sudo writes one line in the log for each time it ran, not for each wrong password.
FAILED_SUDO = "echo wrong | sudo -S -k true; true"
WRONG_PASSWORDS = r"printf 'wrong\nwrong\nwrong\n' | sudo -S -k true; true"
DO_NOT_WAIT = "rule['for'] = '0s'"
# Looks back 3 minutes instead of 30.
LOOK_BACK_LESS = """ask = rule['data'][0]['model']
ask['expr'] = ask['expr'].replace('[30m]', '[3m]')"""
CHANGE_RULE = """import json, sys
rule = json.load(sys.stdin)
{change}
print(json.dumps(rule))"""


def from_outside(address: str) -> Any:
    answer = bench.outside(f"curl -sS --fail-with-body {address}")
    assert answer.returncode == 0, answer.stdout + answer.stderr
    return json.loads(answer.stdout)


def ask_checks(path: str, options: str = "") -> Any:
    token = "$(sudo grep -oP '^CHECKS_TOKEN=\\K.*' /etc/internet/grafana.env)"
    login = f'--cacert /etc/internet/ca.crt -H "Authorization: Bearer {token}"'
    return from_outside(f"{login} {options} {CHECKS}/{path}")


def emails() -> dict[str, str]:
    """What the owner got, by subject. Of the same subject, the newest."""
    found = from_outside(f"'{MAILBOX}/messages?limit=200'")["messages"]
    return {mail["Subject"]: mail["ID"] for mail in reversed(found)}


def text_of(subject: str) -> str:
    identity = wait_for(lambda: emails().get(subject), f"email {subject!r}", PATIENCE)
    mail = from_outside(f"{MAILBOX}/message/{identity}")
    assert [to["Address"] for to in mail["To"]] == ["owner@example.com"]
    return " ".join((mail["Text"] or mail["HTML"]).split())


def change_rule(rule: str, change: str) -> None:
    ask = f'curl -sS --fail-with-body --user "{ADMIN}" {RULES}/{rule}'
    program = shlex.quote(CHANGE_RULE.format(change=change))
    bench.outside(
        f"""set -o pipefail; {ask} | python3 -c {program} |
        {ask} -X PUT -H 'Content-Type: application/json' --data @- >/dev/null"""
    ).check_returncode()


def add_check(job: str, website: str) -> None:
    """Of a website that never answers. Example: add_check("web1/shop", "https://gone…")

    shop itself was away for a moment after the install, when the server restarted. If that
    is less than 10 minutes ago, it is still the same problem, and brings no second email.
    """
    check = {
        "job": job,
        "target": website,
        "frequency": 60_000,
        "settings": {"http": {"validStatusCodes": [200]}},
    }
    ask_checks("add", f"--data '{json.dumps(check)}'")


@pytest.fixture(scope="module")
def watched_server(follow: Path) -> None:
    """web1 with blog on its first release. All tests here share it, unlike elsewhere."""
    load("following")
    healthy = 'vps_app_healthy{server="web1"}'
    assert wait_for(lambda: watched.numbers(healthy), "number")


@pytest.fixture(scope="module")
def trouble(watched_server: None) -> None:
    """Everything at once, because each email takes minutes."""
    # The real ones here only last a week, so their email would be the first to arrive.
    bench.as_root(SHORT_CERTIFICATES)
    wait_for(lambda: watched.numbers(SHORT_ONE_IS_KNOWN), "short certificate")
    bench.outside(f"curl -sS -X DELETE {MAILBOX}/messages").check_returncode()
    for rule in IMPATIENT:
        change_rule(rule, DO_NOT_WAIT)
    say("noise", times=20_000)
    bench.outside(FAILED_LOGINS)
    for _ in range(3):
        bench.ssh(bench.TUNNEL, FAILED_SUDO, "alice", "alice-laptop")
        # Types the right one, so that the lockout never gets to five and shuts us out.
        bench.as_root("true")
    releases.build("unsigned")
    releases.move_tag("unsigned")
    for script in (CRASH, FORGET_COPIES, STRANGE_LOGIN, HUNGRY):
        bench.as_root(script)
    bench.as_root(FILL_MEMORY)
    bench.as_root(FILL_DISK)
    bench.as_root("docker pause app-shop-web-1")
    add_check("web1/shop", "https://gone.example.com/")
    add_check("web1/shop/every-5-minutes", "https://nowhere.example.com/")
    # Last, because every as_root() types the right password, and the count starts again.
    bench.ssh(bench.TUNNEL, WRONG_PASSWORDS, "alice", "alice-laptop")


def test_M1_every_alert_is_tried_here() -> None:
    files = [yaml.safe_load(file.read_text()) for file in ALERT_FILES.glob("*.yml")]
    names = {alert["name"] for alerts in files for alert in alerts}
    assert names == {*TROUBLE, *TRIED_ALONE}


@pytest.mark.usefixtures("watched_server")
def test_M1_the_heartbeat_reaches_the_second_service() -> None:
    called = "sudo grep -c POST /srv/heartbeats.log"
    wait_for(lambda: bench.outside(called).returncode == 0, "heartbeat", PATIENCE)


@pytest.mark.usefixtures("watched_server")
def test_M3_both_websites_are_checked_every_minute_from_outside() -> None:
    found = {
        check["job"]: (check["target"], check["frequency"])
        for check in ask_checks("list")
    }
    assert found == {
        "web1/blog": ("https://blog.example.com/healthz", 60_000),
        "web1/shop": ("https://shop.example.com/healthz", 60_000),
    }


@pytest.mark.usefixtures("watched_server")
def test_M2_nobody_gets_into_grafana_without_the_owners_token() -> None:
    trusted = "--cacert /etc/internet/ca.crt -o /dev/null -w '%{http_code}'"
    for path in ("api/folders", "checks/api/v1/check/list"):
        asked = f"curl -sS {trusted} https://localhost:2300/{path}"
        assert bench.outside(asked).stdout == "401", path


@pytest.mark.usefixtures("trouble")
@pytest.mark.parametrize("name", TROUBLE)
def test_M1_trouble_arrives_as_an_email_that_says_where(name: str) -> None:
    text = text_of(f"{name} on web1")
    print(text[:300])
    assert TROUBLE[name] in text
    assert "[no value]" not in text and "$labels" not in text


@pytest.mark.usefixtures("trouble")
@pytest.mark.parametrize("panel", PANELS.values(), ids=PANELS)
def test_M8_every_panel_has_something_to_show(panel: dict[str, Any]) -> None:
    """A mistake in a question is no error in Grafana, which only says "No data".

    Tried in the middle of all the trouble, because some panels only show trouble.
    """
    query = panel["query"]
    for name, chosen in NOTHING_CHOSEN.items():
        query = query.replace(name, chosen)
    if panel["shows"] == "log":
        wait_for(lambda: watched.lines(query), "line")
        return
    named = set(re.findall(r"{{ (\w+) }}", panel["name"]))
    for labels in wait_for(lambda: watched.labels(query), "number"):
        assert named <= labels.keys(), "the name of a line would have a gap"


@pytest.mark.usefixtures("trouble")
def test_M1_numbers_that_are_missing_are_reported() -> None:
    bench.as_root("echo broken > /etc/vps-deploy/settings.json")
    text = text_of("Numbers missing on web1")
    assert "web1 cannot find out about its deploys" in text


@pytest.mark.usefixtures("trouble")
def test_M1_logs_that_do_not_arrive_are_reported() -> None:
    """Otherwise the alerts about logins would be blind, and nobody would know."""
    change_rule("vps-logs-missing", LOOK_BACK_LESS)
    bench.outside("sudo systemctl stop loki").check_returncode()
    text = text_of("Logs missing on web1")
    assert "No log line of web1 reached Grafana" in text


@pytest.mark.usefixtures("trouble")
def test_M1_a_silent_server_is_reported() -> None:
    """After all others on this server, because nothing arrives from here on."""
    bench.as_root("systemctl stop alloy")
    assert "Nothing arrived from web1" in text_of("No data on web1")


@pytest.mark.usefixtures("installed_server")
def test_M6_apps_are_updated_while_grafana_is_away() -> None:
    bench.outside("sudo systemctl stop grafana").check_returncode()
    applied = bench.apply("--tags", "apps")
    assert applied.returncode == 0, applied.stdout[-3000:]
    assert "the alerts at Grafana are not" in applied.stdout
