"""The server itself. One test per requirement (PRD section 6, Server)."""

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app_files import App
from conftest import Server

NIGHT = range(2, 5)  # hours, so 02:00 to 04:59


def test_D2_system_is_ubuntu_2604(server: Server) -> None:
    release = server.as_operator(". /etc/os-release && echo $ID $VERSION_ID")
    assert release == "ubuntu 26.04"


def test_H1_baseline_is_active(server: Server) -> None:
    expected = {
        "kernel.kptr_restrict": "2",
        "kernel.yama.ptrace_scope": "2",
        "fs.suid_dumpable": "0",
        "net.ipv4.conf.all.accept_redirects": "0",
        "net.ipv6.conf.all.accept_redirects": "0",
        "net.ipv4.conf.all.rp_filter": "1",
        "net.ipv4.tcp_syncookies": "1",
    }
    lines = server.as_root(f"sysctl {' '.join(expected)}").splitlines()
    assert dict(line.split(" = ") for line in lines) == expected


def test_H1_passwords_of_people_do_not_expire(
    server: Server, settings: dict[str, Any]
) -> None:
    for person in settings["people"]:
        shadow = server.as_root(f"getent shadow {person['name']}").split(":")
        assert shadow[4] in ("", "99999"), "an expired password also blocks key logins"


def test_H1_home_folders_are_private(server: Server, settings: dict[str, Any]) -> None:
    for person in settings["people"]:
        folder = f"/home/{person['name']}"
        assert server.as_root(f"stat --format=%a {folder}") == "700", folder


def test_H2_time_zone_is_the_one_in_the_config(
    server: Server, settings: dict[str, Any]
) -> None:
    zone = server.as_operator("timedatectl show --property=Timezone --value")
    assert zone == settings["time_zone"]


def test_H2_updates_install_at_night(server: Server, settings: dict[str, Any]) -> None:
    timers = "systemctl list-timers apt-daily-upgrade.timer --output=json"
    next_run = json.loads(server.as_operator(timers))[0]["next"] / 1_000_000
    local_time = datetime.fromtimestamp(next_run, ZoneInfo(settings["time_zone"]))
    assert local_time.hour in NIGHT, f"the next updates install at {local_time}"


def test_H2_security_updates_and_reboots_are_on(server: Server) -> None:
    lines = server.as_operator("apt-config dump").splitlines()
    active = dict(line.rstrip(";").split(" ", 1) for line in lines)
    assert active["APT::Periodic::Update-Package-Lists"] == '"1"'
    assert active["APT::Periodic::Unattended-Upgrade"] == '"1"'
    assert active["Unattended-Upgrade::Automatic-Reboot"] == '"true"'
    reboot = active["Unattended-Upgrade::Automatic-Reboot-Time"].strip('"')
    assert int(reboot.split(":")[0]) in NIGHT, f"it restarts at {reboot}"
    sources = [line for line in lines if "Allowed-Origins::" in line]
    assert any("-security" in line for line in sources), sources


def test_H2_nothing_is_left_out_at_the_next_restart(server: Server) -> None:
    """Units that wait for each other in a circle: Linux starts without some of them.

    The server runs fine until then, and may come back at night without its network.
    """
    said = server.as_root("systemd-analyze verify default.target 2>&1")
    circles = [line for line in said.splitlines() if "ordering cycle" in line]
    assert circles == []


def test_H3_only_expected_services_listen(
    server: Server, settings: dict[str, Any], apps: list[App]
) -> None:
    web = {("tcp", 80), ("tcp", 443)} if apps else set()
    allowed = web | {
        ("tcp", 22),
        ("udp", settings["wireguard_port"]),
        ("udp", 68),  # asks the provider for an IPv4 address
        ("udp", 546),  # the same for IPv6
    }
    unexpected = []
    for line in server.as_root("ss --tcp --udp --listening --numeric -pH").splitlines():
        protocol, _, _, _, local = line.split()[:5]
        address, port = local.rsplit(":", 1)
        inside_only = address.startswith("127.") or address == "[::1]"
        if not inside_only and (protocol, int(port)) not in allowed:
            unexpected.append(line)
    assert unexpected == []


def test_H4_apparmor_is_enforcing(server: Server) -> None:
    modes = json.loads(server.as_root("aa-status --json"))["profiles"].values()
    assert "enforce" in modes


def test_H4_clock_is_synchronised(server: Server) -> None:
    assert server.as_operator("systemctl is-active chrony.service") == "active"
    # Up to 12 tries, 5 seconds apart: a server that just started needs a moment.
    assert server.works_as_operator("chronyc waitsync 12 0 0 5"), "not synchronised"


def test_H5_logs_are_kept_30_days_with_a_size_cap(server: Server) -> None:
    shown = server.as_operator("systemd-analyze cat-config systemd/journald.conf")
    lines = [line for line in shown.splitlines() if "=" in line and line[0] != "#"]
    active = dict(line.split("=", 1) for line in lines)
    assert active["Storage"] == "persistent"
    assert active["MaxRetentionSec"] == "30day"
    assert active["SystemMaxUse"] == "1G"


def test_H5_there_is_no_second_copy_with_other_limits(server: Server) -> None:
    installed = "dpkg-query --show --showformat='${db:Status-Status}' rsyslog || true"
    assert server.as_operator(installed) != "installed"


def test_H5_logins_are_in_the_log(server: Server) -> None:
    logins = "journalctl -u ssh.service -g 'Accepted publickey' -n 1 --no-pager -q"
    assert server.as_root(logins)
