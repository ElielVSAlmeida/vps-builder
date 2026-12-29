"""Finds out whether a new version works, the way visitors would (P4)."""

import json
from datetime import datetime, timedelta
from typing import Any

from vps_backup.programs import Programs

from vps_deploy.clock import Clock
from vps_deploy.errors import DeployError
from vps_deploy.settings import App
from vps_deploy.web import NoAnswer, Web

LIMIT = timedelta(seconds=60)
BETWEEN_TRIES = 1.0
# Docker starts a program that ends again and again, with longer and longer breaks.
WORKER_HAS_TO_LAST = 5.0


class Unhealthy(DeployError):
    """The version runs, but not as it should."""


class Health:
    """Example: Health(RealWeb(), RealPrograms(), RealClock()).wait(app, "release")"""

    def __init__(self, web: Web, programs: Programs, clock: Clock) -> None:
        self._web = web
        self._programs = programs
        self._clock = clock

    def wait(self, app: App, tag: str) -> None:
        """Until everything that follows the tag works. Raises Unhealthy after a minute."""
        end = self._clock.now() + LIMIT
        websites = app.websites(tag)
        for service in websites:
            self._wait_for_website(app, service, end)
        workers = [name for name in app.services(tag) if name not in websites]
        before = [self._started(app, worker) for worker in workers]
        if workers:
            self._clock.sleep(WORKER_HAS_TO_LAST)
        for worker, started in zip(workers, before, strict=True):
            if started is None or self._started(app, worker) != started:
                raise Unhealthy(f"the worker {worker} does not keep running")

    def _wait_for_website(self, app: App, service: str, end: datetime) -> None:
        while True:
            said = self._ask(app, service)
            if said is None:
                return
            if self._clock.now() >= end:
                raise Unhealthy(
                    f"{service} did not answer 200 at {app.health} within "
                    f"{LIMIT.seconds} seconds: {said}"
                )
            self._clock.sleep(BETWEEN_TRIES)

    def _ask(self, app: App, service: str) -> str | None:
        """What is wrong, or None. Many frameworks refuse a strange name or plain HTTP."""
        networks = (
            self._inspect(app, service).get("NetworkSettings", {}).get("Networks", {})
        )
        address = networks.get(f"app-{app.name}_edge", {}).get("IPAddress")
        if not address:
            return "its container does not run"
        headers = {"Host": app.domain, "X-Forwarded-Proto": "https"}
        try:
            answer = self._web.ask(
                "GET", f"http://{address}:{app.port}{app.health}", headers
            )
        except NoAnswer as error:
            return str(error)
        return None if answer.status == 200 else f"it answered {answer.status}"

    def _started(self, app: App, service: str) -> str | None:
        state = self._inspect(app, service).get("State", {})
        return state.get("StartedAt") if state.get("Running") else None

    def _inspect(self, app: App, service: str) -> dict[str, Any]:
        """Looked up every time, because the address changes with every start."""
        name = f"app-{app.name}-{service}-1"
        answer = self._programs.run(["docker", "inspect", name], {})
        return json.loads(answer.stdout)[0] if answer.returncode == 0 else {}
