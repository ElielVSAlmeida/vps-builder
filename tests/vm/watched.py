"""Asks the stand-in for Grafana Cloud what arrived there."""

import json
import shlex
import time
from collections.abc import Callable
from typing import Any

import bench

NUMBERS = "http://127.0.0.1:9090/api/v1/query"
LINES = "http://127.0.0.1:3100/loki/api/v1/query_range"
COUNTS = "http://127.0.0.1:3100/loki/api/v1/query"


def _ask(address: str, **options: str) -> list[dict[str, Any]]:
    asked = " ".join(
        f"--data-urlencode {shlex.quote(f'{name}={value}')}"
        for name, value in options.items()
    )
    answer = bench.outside(f"curl -sSG --fail-with-body {address} {asked}")
    assert answer.returncode == 0, answer.stdout + answer.stderr
    return json.loads(answer.stdout)["data"]["result"]


def numbers(query: str) -> dict[str, float]:
    """By container, or by app. Example: numbers('vps_app_healthy{app="blog"}')"""
    found = {}
    for series in _ask(NUMBERS, query=query):
        labels = series["metric"]
        name = "/".join(labels[k] for k in ("app", "container") if k in labels)
        found[name] = float(series["value"][1])
    return found


def labels(query: str) -> list[dict[str, str]]:
    """Of everything that has a number. Example: labels("sum by (app) (vps_app_healthy)")"""
    found = _ask(NUMBERS, query=query)
    return [series["metric"] for series in found if series["value"][1] != "NaN"]


def lines(query: str) -> list[tuple[dict[str, str], str]]:
    """Of the last hour, with their labels. Example: lines('{app="blog"}')"""
    found = _ask(LINES, query=query, limit="500")
    return [
        (stream["stream"], line) for stream in found for _, line in stream["values"]
    ]


def count_lines(query: str) -> int:
    """Of the last hour. Example: count_lines('{app="blog"} |= "noise"')"""
    found = _ask(COUNTS, query=f"sum(count_over_time({query} [1h]))")
    return int(found[0]["value"][1]) if found else 0


def wait_for[Found](look: Callable[[], Found], what: str, seconds: int = 150) -> Found:
    """Numbers travel once a minute. Returns the first answer that is not empty."""
    deadline = time.monotonic() + seconds
    while not (found := look()):
        assert time.monotonic() < deadline, f"no {what} within {seconds}s"
        time.sleep(3)
    return found


def wait_for_heartbeat() -> None:
    """Before a complete verify, which wants one of the last 15 minutes.

    Grafana sends one every 5 minutes. It stands still in a snapshot, so on a server that
    was just loaded the last one can be hours old.
    """
    count = "sudo cat /srv/heartbeats.log | grep -c POST || true"
    before = int(bench.outside(count).stdout)
    wait_for(lambda: int(bench.outside(count).stdout) > before, "heartbeat", 420)
