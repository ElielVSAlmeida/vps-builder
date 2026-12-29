"""B1 to B4: the copies at the other provider, read back with the server's own key."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from app_files import App
from conftest import Server
from kept_copies import gaps, lateness

type Times = dict[str, list[datetime]]

REHEARSED_WITHIN = timedelta(days=36)  # it runs on the first Saturday of the month
TIMERS = ("vps-backup.timer", "vps-backup-clean.timer", "vps-backup-rehearse.timer")
WRONG_PASSWORD = "12"  # restic's exit code for it
# The settings stay on the server, because its log keeps every command.
READ_WITH_ANOTHER_PASSWORD = """python3 - <<'PYTHON'
import json, os, subprocess
settings = json.load(open("/etc/vps-backup/settings.json"))["environment"]
settings["RESTIC_PASSWORD"] += " with more behind it"
command = ["timeout", "60", "restic", "--no-cache", "cat", "config"]
run = subprocess.run(command, env={**os.environ, **settings}, capture_output=True)
print(run.returncode)
PYTHON"""


@pytest.fixture(scope="module")
def expected(apps: list[App]) -> list[str]:
    """Every database and folder that the config repo mentions."""
    parts = [part for app in apps for part in app.backup_parts]
    if not parts:
        pytest.skip("no app has data")
    return parts


@pytest.fixture(scope="module")
def listed(server: Server, expected: list[str]) -> list[dict[str, str]]:
    """Asks the storage, not the server's memory of what it did."""
    lines = server.as_root("timeout 120 vps-backup list").splitlines()
    return [json.loads(line) for line in lines]


@pytest.fixture(scope="module")
def times(listed: list[dict[str, str]], expected: list[str]) -> Times:
    found: Times = {part: [] for part in expected}
    for copy in listed:
        part = f"{copy['app']}/{copy['part']}"
        if part in found:
            found[part].append(datetime.fromisoformat(copy["time"]))
    return found


@pytest.fixture(scope="module")
def now(server: Server, expected: list[str]) -> datetime:
    """The server's clock, which also dated the copies."""
    return datetime.fromtimestamp(int(server.as_root("date +%s")), UTC)


@pytest.fixture(scope="module")
def complete(listed: list[dict[str, str]]) -> dict[str, datetime]:
    """The last copy of each part that has everything, as the server remembers it."""
    return {
        f"{copy['app']}/{copy['part']}": datetime.fromisoformat(copy["last"])
        for copy in listed
        if copy["last"]
    }


def test_B1_everything_was_copied_in_the_last_45_minutes(
    times: Times, complete: dict[str, datetime], now: datetime
) -> None:
    late = {
        part: lateness(found, complete.get(part), now) for part, found in times.items()
    }
    wrong = {part: problem for part, problem in late.items() if problem}
    assert not wrong, f"see 'journalctl -u vps-backup' on the server: {wrong}"


def test_B1_copies_are_made_and_cleaned_up_by_themselves(
    server: Server, expected: list[str]
) -> None:
    for question, answer in (("is-active", "active"), ("is-enabled", "enabled")):
        states = server.as_root(f"systemctl {question} {' '.join(TIMERS)} || true")
        assert states.splitlines() == [answer] * len(TIMERS), TIMERS


def test_B2_only_root_can_read_the_key_and_the_password(
    server: Server, expected: list[str]
) -> None:
    paths = "/etc/vps-backup /etc/vps-backup/settings.json"
    shown = server.as_root(f"stat -c '%a %U:%G' {paths}")
    assert shown.splitlines() == ["700 root:root", "600 root:root"]


def test_B2_copies_cannot_be_read_without_the_password(
    server: Server, expected: list[str]
) -> None:
    assert server.as_root(READ_WITH_ANOTHER_PASSWORD) == WRONG_PASSWORD


def test_B3_server_key_cannot_delete_copies_for_good(
    server: Server, expected: list[str]
) -> None:
    """Otherwise whoever takes over the server can destroy every backup."""
    answer = json.loads(server.as_root("timeout 120 vps-backup try-delete"))
    assert answer["event"] == "refused", "make a key that cannot delete: docs/setup.md"


@pytest.fixture(scope="module")
def first(listed: list[dict[str, str]]) -> dict[str, datetime]:
    """When this server copied each part for the first time."""
    return {
        f"{copy['app']}/{copy['part']}": datetime.fromisoformat(copy["first"])
        for copy in listed
        if copy["first"]
    }


def test_B4_copies_from_earlier_days_are_still_there(
    first: dict[str, datetime], times: Times, now: datetime
) -> None:
    missing = {
        part: gaps(found, first[part], now)
        for part, found in times.items()
        if part in first
    }
    assert not {part: gap for part, gap in missing.items() if gap}


def test_B5_newest_copies_were_loaded_last_month(
    server: Server, first: dict[str, datetime], times: Times, now: datetime
) -> None:
    """An app that is new here has until its first rehearsal."""
    lines = server.as_root("vps-backup rehearsals").splitlines()
    results = {result["app"]: result for result in map(json.loads, lines)}
    wrong = {}
    for part in times:
        name = part.split("/")[0]
        result = results.get(name, {"time": None, "problem": None})
        since = result["time"] and datetime.fromisoformat(result["time"])
        since = since or first.get(part, now)
        if result["problem"]:
            wrong[name] = result["problem"]
        elif now - since > REHEARSED_WITHIN:
            wrong[name] = f"not tried since {since}"
    assert not wrong, f"see 'journalctl -u vps-backup-rehearse' on the server: {wrong}"
