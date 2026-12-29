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
    given_up: str = ""  # digest of the last release that did not work,
    given_up_because: str = ""  # which verify shows until there is a newer one
    judged: str = ""  # digest that was refused or failed last,
    ask_after: datetime | None = None  # and when to look at it again
    checked: datetime | None = None  # when the registry last answered
    problem: str | None = None  # the last one that was reported

    @property
    def is_proven(self) -> bool:
        """Whether the current release was healthy at least once."""
        return self.current in self.kept

    def choose(self, release: Release) -> "Track":
        """For bin/apply, which starts it. If it works, confirm() follows."""
        number = max(self.last_number, release.number)
        return replace(self, current=release, kept=(), last_number=number)

    def confirm(self) -> "Track":
        """The current release works."""
        if self.is_proven or self.current is None:
            return self
        return replace(self, kept=(self.current,))

    def forget(self) -> "Track":
        """Nothing follows it any more. Older releases stay forbidden (C5)."""
        return Track(self.image, last_number=self.last_number)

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
        return Track(
            self.image,
            new,
            kept,
            last_number=max(self.last_number, new.number),
            given_up=self.given_up,
            given_up_because=self.given_up_because,
            checked=self.checked,
        )

    def fail(self, reason: str) -> "Track":
        """It was tried and does not work, so it is never tried again (P4)."""
        assert self.starting is not None
        return replace(
            self,
            starting=None,
            last_number=max(self.last_number, self.starting.number),
            given_up=self.starting.digest,
            given_up_because=reason,
        )

    def cut_off(self) -> "Track":
        """The server may have restarted for another reason, so once does not count."""
        assert self.starting is not None
        digest = self.starting.digest
        if self.interrupted == digest:
            return self.fail(f"commit {self.starting.commit} was cut off twice")
        return replace(self, starting=None, interrupted=digest)

    def answered(self, digest: str, now: datetime) -> "Track":
        """The registry says what the tag points to. Drops a problem that has passed."""
        problem = self.problem
        if self._is_known(digest):
            problem = None
        elif digest == self.given_up:
            problem = self.given_up_because
        return replace(self, checked=now, problem=problem)

    def needs_no_look(self, digest: str, now: datetime) -> bool:
        """It is a known one, or it was refused a moment ago."""
        if digest == self.given_up or self._is_known(digest):
            return True
        return (
            digest == self.judged
            and self.ask_after is not None
            and now < self.ask_after
        )

    def _is_known(self, digest: str) -> bool:
        """It runs, or someone went back from it by hand (P5)."""
        newer = self.kept[: self.kept.index(self.current)] if self.is_proven else ()
        current = [self.current] if self.current else []
        return digest in [release.digest for release in (*newer, *current)]

    def older(self) -> Release:
        """The healthy release before the current one."""
        before = self._from_current()[1:]
        if not before:
            raise DeployError("there is no older release on this server")
        return before[0]

    def _from_current(self) -> tuple[Release, ...]:
        if not self.is_proven:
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
