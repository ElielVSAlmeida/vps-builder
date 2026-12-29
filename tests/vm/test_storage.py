"""The stand-in for Backblaze has the same limits, or the backup tests would prove nothing.

Needs the test machines: tests/vm/start
"""

import bench
import pytest


def status(path: str, *options: str) -> str:
    """What the storage answers to one request with the server's key."""
    request = (
        f'--user "$SERVER_KEY_ID:$SERVER_KEY" {" ".join(options)} "$BUCKET/{path}"'
    )
    return bench.storage(f"curl -s -o /dev/null -w '%{{http_code}}' {request}")


def owner(options: str, path: str) -> str:
    return bench.storage(
        f'curl -s --user "$OWNER_KEY_ID:$OWNER_KEY" {options} "$BUCKET/{path}"'
    )


def version_of(path: str) -> str:
    headers = owner("--head", path).splitlines()
    found = [line for line in headers if line.lower().startswith("x-amz-version-id:")]
    return found[0].split(":")[1].strip()


@pytest.mark.usefixtures("installed_server")
def test_B3_server_key_hides_files_but_cannot_delete_them() -> None:
    assert status("note", "--upload-file /etc/hostname") == "200"
    version = version_of("note")

    assert status(f"note?versionId={version}", "--request DELETE") == "403"
    assert status("note", "--request DELETE") == "204"
    assert status("note") == "404"
    assert owner("", f"note?versionId={version}") == "outside\n"


@pytest.mark.usefixtures("installed_server")
def test_clocks_agree_after_a_saved_state_is_loaded() -> None:
    """The storage refuses requests that are 15 minutes off."""
    apart = int(bench.as_root("date +%s")) - int(bench.outside("date +%s").stdout)
    assert abs(apart) < 10
