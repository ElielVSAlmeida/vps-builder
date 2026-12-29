"""A fresh server ends up passing every check, and stays that way.

Needs the test machines: tests/vm/start
"""

import re

import bench
import pytest
from watched import wait_for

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
    # The saved server can be hours old by now, and then its last copies are too. The last
    # heartbeat as well: Grafana sends one every 5 minutes.
    heartbeats = "sudo cat /srv/heartbeats.log | grep -c POST || true"
    before = int(bench.outside(heartbeats).stdout)
    bench.as_root("vps-backup copy && vps-archive collect && vps-archive upload")
    wait_for(lambda: int(bench.outside(heartbeats).stdout) > before, "heartbeat", 420)
    result = bench.verify()
    assert result.returncode == 0, result.stdout[-3000:]


def test_H1_second_run_changes_nothing() -> None:
    result = bench.apply()
    # Whole steps, because in a loop many lines can come before the one that changed.
    steps = result.stdout.split("\nTASK [")
    changed = [step for step in steps if "\nchanged:" in step]
    clean = bool(re.search(r"changed=0 +unreachable=0 +failed=0", result.stdout))
    assert clean, "\n".join(changed) or result.stdout[-3000:]


def test_H1_only_programs_that_are_not_right_are_installed_again() -> None:
    """Each of the four is wrong in another way: rights, owner, content, and gone."""
    folder = "cd /usr/local/lib/vps-builder"
    look = f"{folder} && stat --format '%n %a %U:%G' */*.py && sha256sum */*.py"
    before = bench.as_root(look)
    bench.as_root(f"""{folder}
        chmod 666 vps_deploy/track.py
        chown daemon vps_deploy/web.py
        echo '# changed by hand' >> vps_backup/__init__.py
        rm vps_archive/__init__.py""")
    assert bench.as_root(look) != before, "NOT TESTED: nothing was wrong"

    result = bench.apply("--tags", "apps")

    assert result.returncode == 0, result.stdout[-3000:]
    assert bench.as_root(look) == before
    installed = re.findall(r"^changed: .*item=(vps_\w+/\w+\.py)\)", result.stdout, re.M)
    assert sorted(installed) == [
        "vps_archive/__init__.py",
        "vps_backup/__init__.py",
        "vps_deploy/track.py",
        "vps_deploy/web.py",
    ]
