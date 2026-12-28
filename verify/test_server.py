"""Checks on the server itself, one test per requirement ID (H6)."""

from testinfra.host import Host


def test_D2_system_is_ubuntu_2604(host: Host) -> None:
    system = host.system_info
    assert (system.distribution, system.release) == ("ubuntu", "26.04")
