"""A fresh server ends up passing every check, and stays that way.

Needs the test machines: tests/vm/start
"""

import re

import bench
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")


def test_databases_answer_before_any_test_starts() -> None:
    """ClickHouse takes the longest. On GitHub it was still starting when verify looked."""
    assert bench.containers_not_ready() == []


def test_A4_undo_timer_starts_before_ssh_and_the_tunnel_restart() -> None:
    log = bench.INSTALL_LOG.read_text()
    undo = log.index("RUNNING HANDLER [undo_timer : Start the undo timer]")
    assert undo < log.index("RUNNING HANDLER [devsec.hardening.ssh_hardening : Restart")
    assert undo < log.index("RUNNING HANDLER [wireguard : Restart WireGuard]")


def test_H6_verify_passes_after_install_and_restart() -> None:
    # The saved server can be hours old by now, and then its last backup is too.
    bench.as_root("vps-backup copy")
    result = bench.verify()
    assert result.returncode == 0, result.stdout[-3000:]


def test_H1_second_run_changes_nothing() -> None:
    result = bench.apply()
    changed = re.findall(r"^TASK \[(.*)\].*\n(?:.*\n)??changed:", result.stdout, re.M)
    assert re.search(r"changed=0 +unreachable=0 +failed=0", result.stdout), changed
