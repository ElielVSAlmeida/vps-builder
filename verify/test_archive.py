"""M9, M10: logs and numbers go to the owner's storage, and can be read there."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from conftest import Server

TIMERS = "vps-archive-collect.timer vps-archive-upload.timer"
# Every hour, one that failed, and a few minutes to upload.
OLDEST_ALLOWED = timedelta(minutes=135)
# Shows only the names of the fields, because the values are what people did. The last line
# may be half a line, when the upload began while it was being written.
READ_BACK = """
folder=$(mktemp -d) && trap 'rm -rf "$folder"' EXIT
timeout 300 vps-archive read {day} "$folder/day.gz" >&2
zcat "$folder/day.gz" | tail -n 2 | head -n 1 | python3 -c '
import json, sys
print(json.dumps(sorted(json.load(sys.stdin))))'
"""


@pytest.fixture(scope="module")
def newest(server: Server, settings: dict[str, Any]) -> datetime:
    """Asks the storage, not the server's memory of what it did."""
    if "monitoring" not in settings or "backup_storage" not in settings:
        pytest.skip("without monitoring and a storage for backups, no log is kept")
    lines = server.as_root("timeout 120 vps-archive list").splitlines()
    here = server.as_root("cat /etc/machine-id")
    times = [
        datetime.fromisoformat(archive["time"])
        for archive in map(json.loads, lines)
        if archive["server"] == here
    ]
    assert times, "never uploaded: see 'journalctl -u vps-archive-upload' on the server"
    return max(times)


def test_M9_logs_were_uploaded_in_the_last_hours(
    server: Server, newest: datetime
) -> None:
    now = datetime.fromtimestamp(int(server.as_root("date +%s")), UTC)
    assert now - newest < OLDEST_ALLOWED, "see 'journalctl -u vps-archive-upload'"


def test_M9_nothing_failed_while_collecting_them(
    server: Server, newest: datetime
) -> None:
    """Uploads go on without it, but with nothing new in them."""
    age = "echo $(($(date +%s) - $(stat -c %Y /var/lib/vps-archive/collected)))"
    seconds = int(server.as_root(age))
    assert seconds < 3600, "see 'journalctl -u vps-archive-collect' on the server"


def test_M9_they_are_uploaded_by_themselves(server: Server, newest: datetime) -> None:
    for question, answer in (("is-active", "active"), ("is-enabled", "enabled")):
        states = server.as_root(f"systemctl {question} {TIMERS} || true")
        assert states.splitlines() == [answer] * len(TIMERS.split()), TIMERS


def test_M10_the_newest_day_can_be_read_back(server: Server, newest: datetime) -> None:
    fields = json.loads(server.as_root(READ_BACK.format(day=newest.date())))
    assert "time" in fields
    assert {"text", "numbers"} & set(fields)
