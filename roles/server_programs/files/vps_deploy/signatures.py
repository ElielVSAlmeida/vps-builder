"""Checks that the owner released an image, for this app and this tag (C5)."""

import json
from dataclasses import dataclass
from typing import Any

from vps_backup.programs import Programs

from vps_deploy.errors import DeployError
from vps_deploy.settings import App


class SignatureError(DeployError):
    """Nobody with the app's key signed this image for this use."""


@dataclass(frozen=True)
class Release:
    """The number is when it was signed, in seconds since 1970, so it only goes up."""

    digest: str
    number: int
    commit: str


class Signatures:
    """Example: Signatures(RealPrograms()).newest(app, "release", digest).number"""

    def __init__(self, programs: Programs) -> None:
        self._programs = programs

    def newest(self, app: App, tag: str, digest: str) -> Release:
        """An image can be signed more than once, such as after staging (P9)."""
        wanted = {"app": app.signed_for, "tag": tag}
        found = [
            Release(digest, int(notes["number"]), notes.get("commit", "unknown"))
            for notes in self._notes(app, wanted, digest)
            if notes.items() >= wanted.items()
            and str(notes.get("number", "")).isdecimal()
        ]
        if not found:
            raise SignatureError(
                f"{app.name}: {app.image}@{digest} has no signature with a number"
            )
        return max(found, key=lambda release: release.number)

    def _notes(
        self, app: App, wanted: dict[str, str], digest: str
    ) -> list[dict[str, Any]]:
        """The signed notes of every signature that fits. No online service is asked."""
        command = ["cosign", "verify", "--key", app.key_file]
        command += ["--rekor-threshold", "0", "--timestamp-threshold", "0"]
        for name, value in wanted.items():
            command += ["--annotations", f"{name}={value}"]
        answer = self._programs.run([*command, f"{app.image}@{digest}"], {})
        if answer.returncode != 0:
            said = (answer.stderr.strip().splitlines() or ["cosign said nothing"])[-1]
            raise SignatureError(f"{app.name}: {app.image}@{digest} is refused: {said}")
        return [entry.get("optional") or {} for entry in json.loads(answer.stdout)]
