"""M9, M10: a day can be read without Grafana, and leads to no visitor.

Needs the test machines: tests/vm/start
"""

import gzip
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import bench
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")

VISITOR = "192.0.2.20"  # the machine "outside"
NOW = "systemctl start vps-archive-collect vps-archive-upload"


def today() -> str:
    return bench.as_root("date +%F").strip()


def bring(folder: Path, day: str) -> subprocess.CompletedProcess[str]:
    """As an operator would, in a folder of their own."""
    command = [bench.PROJECT / "bin/archive", bench.CONFIG, "web1", day]
    environment = {**os.environ, **bench.environment()}
    return subprocess.run(
        command, cwd=folder, env=environment, capture_output=True, text=True
    )


def read(folder: Path, day: str) -> list[dict[str, Any]]:
    result = bring(folder, day)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-1000:]
    text = gzip.decompress((folder / f"web1-{day}.jsonl.gz").read_bytes()).decode()
    return [json.loads(line) for line in text.splitlines()]


def test_M9_M10_a_day_has_everything_once_and_no_visitor(tmp_path: Path) -> None:
    bench.fetch("https://blog.example.com/healthz").check_returncode()
    bench.fetch("https://blog.example.com/only-this-once")
    bench.as_root("logger --tag=marker 'from 192.0.2.77'")
    for _ in range(2):  # the second one finds nothing of this again
        bench.as_root(NOW)
    entries = read(tmp_path, today())

    texts = [entry for entry in entries if "text" in entry]
    visits = [
        json.loads(entry["text"])
        for entry in texts
        if entry.get("app") == "_web" and "only-this-once" in entry["text"]
    ]
    assert len(visits) == 1
    assert visits[0]["request"]["client_ip"] == "192.0.2.0"
    apps = [entry["text"] for entry in texts if "app" in entry]
    assert not any(VISITOR in text for text in apps)

    # Whoever tried to get in is no visitor.
    marked = [entry for entry in texts if entry.get("program") == "marker"]
    assert [entry["text"] for entry in marked] == ["from 192.0.2.77"]

    numbers = [entry["numbers"] for entry in entries if "numbers" in entry][-1]
    for name in ("node_memory_", "vps_app_healthy", "web_requests_total"):
        assert any(found.startswith(name) for found in numbers), name


def test_M10_a_day_that_nobody_has_says_so(tmp_path: Path) -> None:
    result = bring(tmp_path, "2020-01-01")
    assert result.returncode != 0
    assert "there is nothing of 2020-01-01" in result.stdout
    assert list(tmp_path.iterdir()) == []
    left = bench.as_root("find /tmp /var/tmp -name 'day.jsonl.gz'")
    assert left == ""


def test_M9_cleaning_up_the_backups_keeps_the_archives() -> None:
    bench.as_root(NOW)
    bench.as_root("systemctl start vps-backup-clean")
    assert bench.as_root("vps-archive list | wc -l").strip() != "0"


def test_M9_what_reads_the_logs_of_strangers_has_no_key() -> None:
    """A mistake in it must not cost the backups."""
    shown = bench.as_root(
        "systemctl show vps-archive-collect --property=InaccessiblePaths,IPAddressDeny"
    )
    assert "/etc/vps-backup" in shown
    assert "0.0.0.0/0" in shown
