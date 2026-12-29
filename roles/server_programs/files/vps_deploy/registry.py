"""Asks a registry which image a tag points to (P2)."""

import json
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

from vps_deploy.errors import DeployError
from vps_deploy.web import Answer, Web

DOCKER_LOGINS = Path("/root/.docker/config.json")
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
FIRST_WAIT = timedelta(minutes=2)
LONGEST_WAIT = timedelta(hours=1)


class RegistryError(DeployError):
    """The registry did not say which image it is."""


class TooManyRequests(RegistryError):
    """It wants fewer questions, and may say for how long."""

    def __init__(self, image: str, wait: timedelta | None) -> None:
        super().__init__(f"{image}: the registry wants fewer questions")
        self.wait = wait


def longer_wait(previous: timedelta | None, wanted: timedelta | None) -> timedelta:
    """GitHub publishes no limit, so the server has to feel its way.

    Example: longer_wait(timedelta(minutes=2), None) == timedelta(minutes=4)
    """
    if wanted is not None:
        return wanted
    return min(2 * previous, LONGEST_WAIT) if previous else FIRST_WAIT


def read_logins(file: Path) -> dict[str, str]:
    """The logins that Docker uses too (S10). Example: read_logins(DOCKER_LOGINS)"""
    if not file.exists():
        return {}
    logins = json.loads(file.read_text()).get("auths", {})
    return {host: login["auth"] for host, login in logins.items()}


def origin(host: str) -> str:
    """Like Docker, which only trusts a registry on this server without encryption."""
    return f"{'http' if host.startswith('localhost:') else 'https'}://{host}"


class Registry:
    """Example: Registry(RealWeb(), read_logins(DOCKER_LOGINS)).digest(image, "release")"""

    def __init__(self, web: Web, logins: dict[str, str]) -> None:
        self._web = web
        self._logins = logins

    def digest(self, image: str, tag: str) -> str:
        """HEAD is the smallest question there is. The image itself is not downloaded."""
        host, name = image.split("/", 1)
        address = f"{origin(host)}/v2/{name}/manifests/{tag}"
        answer = self._web.ask("HEAD", address, {"Accept": ACCEPT})
        if answer.status == 401:
            allowed = self._permission(image, host, answer)
            headers = {"Accept": ACCEPT, **allowed}
            answer = self._web.ask("HEAD", address, headers)
        self._check(f"{image}:{tag}", answer)
        digest = answer.headers.get("docker-content-digest", "")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise RegistryError(
                f"{image}:{tag}: the registry gave {digest!r} as its digest"
            )
        return digest

    def _permission(self, image: str, host: str, answer: Answer) -> dict[str, str]:
        """What the registry asked for: the login itself, or a token for this image."""
        login = self._logins.get(host)
        basic = {"Authorization": f"Basic {login}"} if login else {}
        wanted = answer.headers.get("www-authenticate", "")
        if not wanted.lower().startswith("bearer "):
            return basic
        details = dict(re.findall(r'(\w+)="([^"]*)"', wanted))
        realm = details.pop("realm", "")
        if not realm.startswith(("https://", "http://localhost:")):
            raise RegistryError(
                f"{image}: the registry sent us to {realm!r} for a token, expected https"
            )
        reply = self._web.ask("GET", f"{realm}?{urlencode(details)}", basic)
        self._check(f"{image}: a token", reply)
        return {"Authorization": f"Bearer {self._token(image, reply.body)}"}

    @staticmethod
    def _token(image: str, body: str) -> str:
        """Registries use either name. The body is not shown, because it may be a secret."""
        try:
            values = json.loads(body)
            return values.get("token") or values["access_token"]
        except (ValueError, KeyError, AttributeError) as error:
            raise RegistryError(
                f"{image}: the registry did not give a token, expected JSON with one"
            ) from error

    @staticmethod
    def _check(what: str, answer: Answer) -> None:
        if answer.status == 429:
            named = answer.headers.get("retry-after", "")
            wait = timedelta(seconds=int(named)) if named.isdecimal() else None
            raise TooManyRequests(what, wait)
        if answer.status != 200:
            raise RegistryError(f"{what}: the registry answered {answer.status}")
