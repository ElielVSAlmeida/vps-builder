"""Who can log in, and how. One test per requirement (PRD section 6, Access)."""

from typing import Any

from conftest import Server


def devices(settings: dict[str, Any]) -> list[dict[str, str]]:
    return [device for person in settings["people"] for device in person["devices"]]


def test_A1_login_goes_through_the_tunnel(
    server: Server, settings: dict[str, Any]
) -> None:
    # The value is: client address, client port, server address, server port.
    connected_to = server.as_operator("printenv SSH_CONNECTION").split()[2]
    assert connected_to == settings["wireguard_address"]


def test_A2_only_keys_and_never_root(server: Server) -> None:
    active = set(server.as_root("sshd -T").splitlines())
    expected = {
        "permitrootlogin no",
        "passwordauthentication no",
        "kbdinteractiveauthentication no",
        "authenticationmethods publickey",
        "allowgroups vps-admins",
        "authorizedkeysfile .ssh/authorized_keys",
    }
    assert expected - active == set(), "these SSH settings are not active"


def test_A2_root_has_no_key_and_no_password(server: Server) -> None:
    keys = server.as_root("cat /root/.ssh/authorized_keys 2>/dev/null || true")
    assert keys.strip() == ""
    assert server.as_root("passwd --status root").split()[1] == "L", "not locked"


def test_A3_only_people_in_the_config_have_an_account(
    server: Server, settings: dict[str, Any]
) -> None:
    accounts = server.as_root("getent passwd | awk -F: '$3 >= 1000 && $3 < 60000'")
    found = {line.split(":")[0] for line in accounts.splitlines()}
    assert found == {person["name"] for person in settings["people"]}


def test_A3_only_device_keys_in_the_config_can_log_in(
    server: Server, settings: dict[str, Any]
) -> None:
    for person in settings["people"]:
        file = f"/home/{person['name']}/.ssh/authorized_keys"
        lines = server.as_root(f"cat {file}").splitlines()
        found = {line for line in lines if line and not line.startswith("#")}
        assert found == {device["ssh_key"] for device in person["devices"]}, file


def test_A3_only_devices_in_the_config_can_join_the_tunnel(
    server: Server, settings: dict[str, Any]
) -> None:
    lines = server.as_root("wg show wg0 allowed-ips").splitlines()
    found = {tuple(line.split("\t")) for line in lines}
    assert found == {
        (device["wireguard_public_key"], f"{device['wireguard_address']}/32")
        for device in devices(settings)
    }


def test_A4_undo_is_installed_and_not_waiting(server: Server) -> None:
    state = "systemctl show vps-undo.timer -p LoadState -p ActiveState -p UnitFileState"
    assert set(server.as_root(state).splitlines()) == {
        "LoadState=loaded",
        "ActiveState=inactive",
        "UnitFileState=disabled",
    }, "the last run did not finish; run bin/apply again"


def test_A4_last_run_reached_the_end(server: Server) -> None:
    """Otherwise services may still run with old settings, and these checks read the new ones."""
    marker = server.as_root("ls /run/vps-builder-unfinished 2>/dev/null || true")
    assert marker == "", "the last run was interrupted; run bin/apply again"


def test_A5_sudo_needs_a_password(server: Server) -> None:
    assert not server.works_as_operator("sudo --reset-timestamp --non-interactive true")
    rules = "grep -rhE '^[^#]*NOPASSWD' /etc/sudoers /etc/sudoers.d || true"
    assert server.as_root(rules) == ""


def test_A5_sudo_use_is_logged(server: Server) -> None:
    recent = "journalctl -t sudo --since=-15min --no-pager -g 'COMMAND=' -q"
    assert server.as_root(recent), "this check used sudo, but the log does not show it"
