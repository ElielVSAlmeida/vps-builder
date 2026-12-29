"""What the server knows about the releases of one app and tag."""

from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from typing import Any

from vps_deploy.errors import DeployError
from vps_deploy.signatures import Release

KEPT = 3  # releases that stay on the server for going back (P5)
TIMES = ("ask_after", "checked")


@dataclass(frozen=True)
class Track:
    """Each method returns a changed one. Example: Track(image).begin(release).succeed()"""

    image: str
    current: Release | None = None
    kept: tuple[Release, ...] = ()  # healthy ones, the newest first
    starting: Release | None = None  # set until it is known whether it works
    interrupted: str = ""  # digest of a release that something cut off once
    last_number: int = 0  # no older release may run any more
    judged: str = ""  # digest that was refused or failed last,
    ask_after: datetime | None = None  # and when to look at it again
    checked: datetime | None = None  # when the registry last answered
    problem: str | None = None  # the last one that was reported

    def begin(self, release: Release) -> "Track":
        return replace(self, starting=release)

    def succeed(self) -> "Track":
        """The one that was starting is the current one now."""
        new = self.starting
        assert new is not None
        if new in self.kept:  # someone went back to it
            kept = self.kept
        else:
            others = [old for old in self._from_current() if old.digest != new.digest]
            kept = (new, *others)[:KEPT]
        number = max(self.last_number, new.number)
        clean = Track(self.image, new, kept, last_number=number)
        return replace(clean, checked=self.checked)

    def fail(self) -> "Track":
        """It was tried and does not work, so it is never tried again (P4)."""
        assert self.starting is not None
        number = max(self.last_number, self.starting.number)
        return replace(self, starting=None, last_number=number)

    def cut_off(self) -> "Track":
        """The server may have restarted for another reason, so once does not count."""
        assert self.starting is not None
        digest = self.starting.digest
        if self.interrupted == digest:
            return self.fail()
        return replace(self, starting=None, interrupted=digest)

    def older(self) -> Release:
        """The healthy release before the current one."""
        before = self._from_current()[1:]
        if not before:
            raise DeployError("there is no older release on this server")
        return before[0]

    def _from_current(self) -> tuple[Release, ...]:
        if self.current not in self.kept:
            return ()
        return self.kept[self.kept.index(self.current) :]

    def as_json(self) -> dict[str, Any]:
        values = asdict(self)
        for name in TIMES:
            values[name] = values[name] and values[name].isoformat()
        return values

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "Track":
        known = {field.name: values[field.name] for field in fields(cls)}
        for name in ("current", "starting"):
            known[name] = known[name] and Release(**known[name])
        for name in TIMES:
            known[name] = known[name] and datetime.fromisoformat(known[name])
        known["kept"] = tuple(Release(**release) for release in known["kept"])
        return cls(**known)
