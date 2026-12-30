"""Plays Grafana's Synthetic Monitoring: keeps checks, visits the websites, sends the result.

Like the real one, it writes the number probe_success with the labels job and instance.
"""

import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

NUMBERS = "http://127.0.0.1:9090/api/v1/otlp/v1/metrics"
PROBES = [{"id": 7, "name": "Frankfurt", "public": True, "online": True}]
TRUST = ssl.create_default_context(cafile="/etc/internet/ca.crt")

type Check = dict[str, Any]
checks: dict[int, Check] = {}


def is_up(check: Check) -> bool:
    try:
        with urllib.request.urlopen(check["target"], timeout=10, context=TRUST) as page:
            return page.status in check["settings"]["http"]["validStatusCodes"]
    except (OSError, urllib.error.URLError):
        return False


def send(check: Check, success: bool) -> None:
    """Prometheus makes the label job out of the first two names, with a / between them."""
    space, _, name = check["job"].partition("/")
    labels = {
        "service.namespace": space,
        "service.name": name,
        "service.instance.id": check["target"],
    }
    resource = [{"key": k, "value": {"stringValue": v}} for k, v in labels.items()]
    point = {"asDouble": float(success), "timeUnixNano": str(time.time_ns())}
    number = {"name": "probe_success", "gauge": {"dataPoints": [point]}}
    sent = {
        "resourceMetrics": [
            {
                "resource": {"attributes": resource},
                "scopeMetrics": [{"metrics": [number]}],
            }
        ]
    }
    urllib.request.urlopen(
        urllib.request.Request(
            NUMBERS, json.dumps(sent).encode(), {"Content-Type": "application/json"}
        ),
        timeout=10,
    ).close()


def visit_forever() -> None:
    """Sends the last result again every minute, as the real one does with slow checks."""
    due: dict[int, float] = {}
    last: dict[int, bool] = {}
    while True:
        for number, check in list(checks.items()):
            if time.time() >= due.get(number, 0):
                due[number] = time.time() + check["frequency"] / 1000
                last[number] = is_up(check)
            try:
                send(check, last[number])
            except OSError as error:
                print(f"{NUMBERS} did not answer: {error}", flush=True)
        time.sleep(15)


class Api(BaseHTTPRequestHandler):
    """The four questions that vps_grafana asks. The web server checks the token."""

    def do_GET(self) -> None:
        self._answer(PROBES if "/probe/" in self.path else list(checks.values()))

    def do_POST(self) -> None:
        sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        number = max(checks, default=0) + 1
        checks[number] = {**sent, "id": number, "tenantId": 1}
        self._answer(checks[number])

    def do_DELETE(self) -> None:
        checks.pop(int(self.path.rsplit("/", 1)[1]))
        self._answer({"msg": "check deleted"})

    def _answer(self, content: Any) -> None:
        said = json.dumps(content).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def log_message(self, *_: object) -> None:
        return None


if __name__ == "__main__":
    threading.Thread(target=visit_forever, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", 8099), Api).serve_forever()
