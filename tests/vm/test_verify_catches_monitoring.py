"""H6: bin/verify fails when nobody would hear about trouble. Each test breaks one thing.

Needs the test machines: tests/vm/start
"""

import bench
import pytest
from watched import wait_for

pytestmark = pytest.mark.usefixtures("installed_server")

ADMIN = "admin:$(sudo grep -oP '^GF_SECURITY_ADMIN_PASSWORD=\\K.*' /etc/internet/grafana.env)"
GRAFANA = f'curl -sS --fail-with-body --user "{ADMIN}" http://127.0.0.1:3000/api/v1/provisioning'
NOTHING = "true"


def verify_passes(check: str) -> bool:
    """Shows what verify said if it did not. Example: verify_passes("test_M1_messages")"""
    result = bench.verify("-k", check)
    if result.returncode:
        print(result.stdout[-3000:])
    return result.returncode == 0


@pytest.mark.parametrize(
    ("on_the_server", "at_grafana", "check"),
    [
        pytest.param(
            "systemctl stop alloy",
            NOTHING,
            "test_M1_the_collector_runs_and_starts_at_boot",
            id="M1_collector_stopped",
        ),
        pytest.param(
            "chmod 0644 /etc/alloy/token",
            NOTHING,
            "test_M2_the_servers_token_can_only_send",
            id="M2_token_for_everyone",
        ),
        pytest.param(
            "systemctl stop vps-archive-upload.timer",
            NOTHING,
            "test_M9_they_are_uploaded_by_themselves",
            id="M9_archive_not_scheduled",
        ),
        pytest.param(
            # What the collecting reads first. It goes on failing until this is there again.
            "systemctl stop vps-metrics && rm -f /run/vps-metrics/containers.json && "
            "touch --date='2 hours ago' /var/lib/vps-archive/collected && "
            "! systemctl start vps-archive-collect",
            NOTHING,
            "test_M9_nothing_failed_while_collecting_them",
            id="M9_logs_not_collected",
        ),
        pytest.param(
            NOTHING,
            f"{GRAFANA}/alert-rules/vps-site-down -X DELETE",
            "test_M8_alerts_dashboards_and_checks_are_as_in_this_repo",
            id="M8_missing_alert",
        ),
        pytest.param(
            NOTHING,
            "sudo systemctl stop grafana",
            "test_M1_grafana_looks_at_every_alert",
            id="M1_no_grafana",
        ),
    ],
)
def test_H6_broken_monitoring_is_reported(
    on_the_server: str, at_grafana: str, check: str
) -> None:
    # The machines were just restored, and Grafana looks at its alerts once a minute.
    wait_for(lambda: verify_passes(check), f"passing {check}")
    bench.as_root(on_the_server)
    bench.outside(at_grafana).check_returncode()
    result = bench.verify("-k", check)
    assert result.returncode == 1, "verify passed, or could not run"
    assert f"{check}[ansible://web1]" in result.stdout.split("FAILED")[-1]
