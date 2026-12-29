"""H6: bin/verify fails when the backups are unsafe or missing. Each test breaks one thing.

Needs the test machines: tests/vm/start
"""

import bench
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")

SETTINGS = "/etc/vps-backup/settings.json"
# Runs restic with the server's own settings, which never leave the server.
RESTIC = (
    "python3 -c 'import json, os, sys; "
    f'known = json.load(open("{SETTINGS}"))["environment"]; '
    'os.execvpe("restic", sys.argv, {**os.environ, **known})\' --quiet --retry-lock=2m'
)


def remember(kind: str, name: str, value: str) -> str:
    """Change what the server remembers. The value is Python."""
    return f"""python3 - <<'PYTHON'
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
long_ago = (datetime.now(UTC) - timedelta(days=40)).isoformat()
file = Path("/var/lib/vps-backup/state.json")
known = json.loads(file.read_text())
known.setdefault("{kind}", {{}})["{name}"] = {value}
file.write_text(json.dumps(known))
PYTHON"""


BROKEN = {
    "B1_old_copy": (
        f"{RESTIC} rewrite --forget --new-time '2026-01-01 00:00:00' --tag part=redis",
        "test_B1_everything_was_copied_in_the_last_45_minutes",
    ),
    "B1_hidden_copy": (
        f"{RESTIC} forget --unsafe-allow-remove-all --tag app=blog,part=postgres",
        "test_B1_everything_was_copied_in_the_last_45_minutes",
    ),
    "B1_incomplete_copies": (
        remember("last_copies", "blog/files", "long_ago"),
        "test_B1_everything_was_copied_in_the_last_45_minutes",
    ),
    "B1_wrong_key": (
        f"""sed -i -E 's/("AWS_SECRET_ACCESS_KEY": ")/\\1wrong/' {SETTINGS}""",
        "test_B1_everything_was_copied_in_the_last_45_minutes",
    ),
    "B1_timer_stopped": (
        "systemctl stop vps-backup-clean.timer",
        "test_B1_copies_are_made_and_cleaned_up_by_themselves",
    ),
    "B1_timer_lost_at_boot": (
        "systemctl disable vps-backup.timer",
        "test_B1_copies_are_made_and_cleaned_up_by_themselves",
    ),
    "B2_settings_open_to_others": (
        f"chmod 0644 {SETTINGS}",
        "test_B2_only_root_can_read_the_key_and_the_password",
    ),
    "B4_earlier_days_are_gone": (
        remember("first_copies", "blog/postgres", "long_ago"),
        "test_B4_copies_from_earlier_days_are_still_there",
    ),
    "B5_rehearsal_failed": (
        remember("rehearsals", "blog", '{"time": long_ago, "problem": "it is empty"}'),
        "test_B5_newest_copies_were_loaded_last_month",
    ),
    "B5_no_rehearsal_for_long": (
        remember("rehearsals", "blog", '{"time": long_ago, "problem": None}'),
        "test_B5_newest_copies_were_loaded_last_month",
    ),
}


def assert_reported(check: str) -> None:
    result = bench.verify("-k", check, "--tb=line")
    assert result.returncode == 1, f"verify passed, or could not run: {result.stdout}"
    assert f"{check}[ansible://web1]" in result.stdout.split("FAILED")[-1]
    assert "NOT TESTED" not in result.stdout, "it failed for another reason"


@pytest.mark.parametrize("name", BROKEN)
def test_H6_unsafe_backups_are_reported(name: str) -> None:
    sabotage, check = BROKEN[name]
    bench.as_root("systemctl stop vps-backup.service && vps-backup copy")
    if "timer" not in name:  # or it could repair what this breaks
        bench.as_root("systemctl stop vps-backup.timer")
    bench.as_root(sabotage)
    assert_reported(check)


def test_H6_key_that_can_delete_is_reported() -> None:
    """Such as one from Backblaze's website, which offers no other kind (B3)."""
    bench.storage("""set -e
        owner() { curl -sS --fail-with-body --user "$OWNER_KEY_ID:$OWNER_KEY" "$@"; }
        owner "$BUCKET?policy" |
            sed 's/"s3:DeleteObject"/"s3:DeleteObject", "s3:DeleteObjectVersion"/' > /tmp/policy
        grep -q DeleteObjectVersion /tmp/policy
        owner -X PUT "$BUCKET?policy" --data @/tmp/policy""")
    assert_reported("test_B3_server_key_cannot_delete_copies_for_good")
