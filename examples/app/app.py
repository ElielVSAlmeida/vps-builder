"""A small app that follows every rule of docs/app-guide.md, with nothing to install.

python3 app.py           the website, on port 8080
python3 app.py worker    the background job
"""

import json
import os
import signal
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LAST_JOB = Path("/data/last-job")


def secret(name: str) -> str:
    """Read a secret. Example: secret("mail_password")"""
    return Path("/run/secrets", name).read_text().strip()


def log(**event: object) -> None:
    """One line of JSON. The server keeps what a container prints."""
    print(json.dumps(event), flush=True)


class Website(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            return self.answer({"ready": True})
        return self.answer(
            {
                "has_mail_password": bool(secret("mail_password")),
                "has_database_url": "DATABASE_URL" in os.environ,
                "last_job": LAST_JOB.read_text() if LAST_JOB.exists() else None,
            }
        )

    def answer(self, content: dict[str, object]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(content).encode())

    def log_message(self, format: str, *args: object) -> None:
        """No visitor address and no query, because both can be personal data.

        The server's own log has the same ID, so both lines can be found together.
        """
        path, request_id = self.path.partition("?")[0], self.headers["X-Request-ID"]
        log(event="request", path=path, request_id=request_id)


def work() -> None:
    while True:
        LAST_JOB.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        log(event="job done")
        time.sleep(60)


def stop(number: int, frame: object) -> None:
    """Without this, the server waits 10 seconds and then kills the app."""
    log(event="stopping")
    sys.exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    if sys.argv[1:] == ["worker"]:
        work()
    # "" means every address. An app that listens on 127.0.0.1 cannot be reached.
    ThreadingHTTPServer(("", 8080), Website).serve_forever()
