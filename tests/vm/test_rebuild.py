"""B6: after the worst day, a server and its data are back within an hour.

One long test, because every step needs the one before it. The rescue command comes from
docs/setup.md, so what the test proves is what the guide says.
Needs the test machines: tests/vm/start
"""

import re
import time
from pathlib import Path

import bench
import pytest
from conftest import correct_clock
from test_restore import copy_now, read, write

GUIDE = bench.PROJECT / "docs" / "setup.md"
HOUR = 3600
NEW_BUCKET = "web1-rescued"
STORAGE = "192.0.2.20:7070"
# What step 3 of the guide does at Backblaze, for the stand-in.
MAKE_BUCKET = f"""
new=${{BUCKET%/*}}/{NEW_BUCKET}
owner() {{ curl -sS --fail-with-body --user "$OWNER_KEY_ID:$OWNER_KEY" "$@"; }}
owner "$BUCKET?policy" | sed 's#s3:::web1#s3:::{NEW_BUCKET}#g' > /tmp/policy
owner -X PUT "$new"
owner "$BUCKET?versioning" > /tmp/versioning  # Backblaze always keeps old versions
owner -X PUT "$new?versioning" --data @/tmp/versioning
owner -X PUT "$new?policy" --data @/tmp/policy
"""


def rescue_command(before: str) -> str:
    """The guide's own lines, with the names and keys of the test machines filled in."""
    section = GUIDE.read_text().split("### After an attack")[1].split("\n## ")[0]
    blocks = re.findall(r"```sh\n(.*?)```", section, re.S)
    command = next(block for block in blocks if "rclone copy" in block)
    for name, value in {
        "s3.REGION.backblazeb2.com": STORAGE,
        "=REGION": "=us-east-1",  # with the sign, because a variable is called ..._REGION
        "<rescue key_id>": '"$OWNER_KEY_ID"',
        "<rescue key>": '"$OWNER_KEY"',
        "2026-12-29T14:00:00Z": before,
        "OLD_BUCKET": "web1",
        "NEW_BUCKET": NEW_BUCKET,
    }.items():
        assert name in command, f"the guide no longer says {name!r}"
        command = command.replace(name, value)
    return command


def hide_everything() -> None:
    """What an attacker can do with the key that is on the server."""
    install = "sudo sh -c 'apt-get update -q && apt-get install -qy rclone'"
    bench.outside(install).check_returncode()
    settings = f"RCLONE_S3_PROVIDER=Other RCLONE_S3_ENDPOINT=https://{STORAGE}"
    key = 'RCLONE_S3_ACCESS_KEY_ID="$SERVER_KEY_ID" '
    key += 'RCLONE_S3_SECRET_ACCESS_KEY="$SERVER_KEY"'
    bench.storage(f"{settings} {key} rclone delete :s3:web1")
    listing = 'curl -s --user "$OWNER_KEY_ID:$OWNER_KEY" "$BUCKET?list-type=2"'
    assert "<Contents>" not in bench.storage(listing), "NOT TESTED: not all is hidden"


@pytest.mark.usefixtures("installed_server")
def test_B3_B6_a_lost_server_and_hidden_backups_come_back(tmp_path: Path) -> None:
    write("precious")
    copy_now()
    before = bench.outside("date --utc +%Y-%m-%dT%H:%M:%SZ").stdout.strip()
    time.sleep(2)
    hide_everything()
    assert "have disappeared" in bench.as_root("vps-backup prepare || true")
    # Its whole name, because "B1" is also in "web1", which every check has in its name.
    hidden = bench.verify("-k", "test_B1_everything_was_copied")
    assert hidden.returncode == 1, "NOT NOTICED"

    began = time.monotonic()
    bench.storage(MAKE_BUCKET)
    bench.storage(rescue_command(before))
    config = tmp_path / "config"
    bench.run("cp", "-r", str(bench.CONFIG), str(config)).check_returncode()
    keys = (bench.BENCH / "storage.env").read_text().splitlines()
    known = dict(line.split("=", 1) for line in keys)
    place = {"key_id": known["SERVER_KEY_ID"], "key": known["SERVER_KEY"]}
    place["url"] = f"s3:https://{STORAGE}/{NEW_BUCKET}"
    bench.set_secret(config, "backup_storage", place)

    bench.snapshot("load", "fresh", "web1")
    bench.ssh(bench.PUBLIC, correct_clock()).check_returncode()
    result = bench.apply(config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    assert "backups of this app that this server did not make" in result.stdout
    result = bench.run("bin/restore", str(config), "web1", "--yes")
    assert result.returncode == 0, result.stdout[-3000:]
    took = time.monotonic() - began
    assert read() == ["precious"] * 4
    assert took < HOUR, f"it took {took / 60:.0f} minutes"
    print(f"back after {took / 60:.0f} minutes")

    bench.as_root("vps-backup copy")
    checks = bench.verify("-k", "backup or C4 or W1", config=config)
    assert checks.returncode == 0, checks.stdout[-3000:]
