"""The app that the tests run on web1. It reports what it can read, write and reach.

/healthz              answers 200
/crash                hangs up without an answer, like a program that dies
/say?text=T&times=N   prints a text into its log, N times
/report?reach=H:P     JSON: its secrets, settings, visitor, and whether H:P accepts it
"""

import json
import os
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HEARTBEAT = Path("/data/worker")
FOLDERS = ("/", "/tmp", "/data", "/var/cache/blog")


def can_reach(target: str) -> bool:
    host, port = target.rsplit(":", 1)
    try:
        with socket.create_connection((host, int(port)), timeout=3):
            return True
    except OSError:
        return False


def can_write(folder: str) -> bool:
    try:
        Path(folder, "probe").write_text("x")
    except OSError:
        return False
    return True


class Page(BaseHTTPRequestHandler):
    crashes = 0

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/healthz":
            return self.answer("ok")
        if url.path == "/crash":
            Page.crashes += 1
            return None
        asked = parse_qs(url.query)
        if url.path == "/say":
            print("\n".join(asked["text"] * int(asked["times"][0])), flush=True)
            return self.answer("said")
        targets = asked.get("reach", [])
        secrets = Path("/run/secrets")
        report = {
            "visitor": self.headers.get("X-Forwarded-For"),
            "site": "{X-Forwarded-Proto}://{X-Forwarded-Host}".format_map(self.headers),
            "secrets": {f.name: f.read_text() for f in secrets.glob("*")},
            "greeting": os.environ.get("GREETING"),
            "test": os.environ.get("AB_TEST"),
            "version": os.environ.get("AB_VERSION"),
            "color": os.environ.get("COLOR"),
            "login": self.headers.get("Authorization"),
            "request_id": self.headers.get("X-Request-ID"),
            "crashes": self.crashes,
            "writes": {name: can_write(name) for name in FOLDERS},
            "worker": HEARTBEAT.exists() and time.time() - HEARTBEAT.stat().st_mtime,
            "reaches": {target: can_reach(target) for target in targets},
        }
        return self.answer(json.dumps(report))

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", 0))
        self.answer(str(len(self.rfile.read(size))))

    def answer(self, text: str) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(text.encode())


def work_forever() -> None:
    while True:
        HEARTBEAT.write_text("working")
        time.sleep(1)


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        work_forever()
    ThreadingHTTPServer(("", 8080), Page).serve_forever()
