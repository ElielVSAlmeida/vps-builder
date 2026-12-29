"""What the server knows about its backups, its releases and dates that matter."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from vps_backup import settings as backup_settings
from vps_backup import state as backup_state
from vps_backup.programs import Programs
from vps_deploy import settings as deploy_settings
from vps_deploy import state as deploy_state

from vps_metrics.numbers import Number

# Caddy keeps one folder per authority in it.
CADDY = Path("/srv/caddy/data/caddy/certificates")


def backup_numbers(
    apps: list[backup_settings.App], state: backup_state.State
) -> list[Number]:
    """A part that was never copied counts as copied in 1970 (B1)."""
    numbers = []
    for app in apps:
        for part in app.parts:
            last = state.last_copy(app.name, part)
            age = last.timestamp() if last else 0
            labels = {"app": app.name, "part": part}
            numbers.append(Number("vps_backup_last_copy_seconds", labels, age))
        if tried := state.rehearsal(app.name):
            is_good = tried[1] is None
            numbers.append(
                Number("vps_backup_rehearsal_ok", {"app": app.name}, is_good)
            )
    return numbers


def archive_numbers(steps: dict[str, Path]) -> list[Number]:
    """When each step of the long-term copy last worked (M9). The role made the files, so on
    a new server their age counts from then."""
    return [
        Number("vps_archive_last_success_seconds", {"step": step}, file.stat().st_mtime)
        for step, file in steps.items()
        if file.exists()
    ]


def deploy_numbers(
    apps: list[deploy_settings.App], state: deploy_state.State
) -> list[Number]:
    """1 while the newest release was refused or does not work (P4)."""
    return [
        Number(
            "vps_deploy_failed",
            {"app": app.name, "release": tag},
            state.track(app, tag).problem is not None,
        )
        for app in apps
        for tag in app.tags
    ]


def read_expiry(programs: Programs, certificate: Path) -> datetime:
    """Example: read_expiry(RealPrograms(), Path("/srv/caddy/config/cloudflare.pem"))"""
    options = ["-noout", "-enddate", "-dateopt", "iso_8601"]
    command = ["openssl", "x509", *options, "-in", str(certificate)]
    answer = programs.run(command, {})
    if answer.returncode != 0:
        raise ValueError(f"{certificate} is no certificate: {answer.stderr.strip()}")
    return datetime.fromisoformat(answer.stdout.strip().removeprefix("notAfter="))


class Certificates:
    """Reads each one again only after it changed, because openssl is a program of its own.

    Example: Certificates(partial(read_expiry, RealPrograms())).expiry(file)
    """

    def __init__(self, read: Callable[[Path], datetime]) -> None:
        self._read = read
        self._known: dict[Path, tuple[float, datetime]] = {}

    def expiry(self, file: Path) -> datetime | None:
        """None if there is no such file."""
        try:
            changed = file.stat().st_mtime
        except FileNotFoundError:
            return None
        known = self._known.get(file)
        if not known or known[0] != changed:
            known = self._known[file] = (changed, self._read(file))
        return known[1]


def website_certificates(domains: list[str], caddy: Path = CADDY) -> dict[str, Path]:
    """The newest one of each, or a file that does not exist.

    Example: website_certificates(["blog.example.com"])["blog.example.com"]
    """
    found = {}
    for domain in domains:
        files = caddy.glob(f"*/{domain}/{domain}.crt")
        newest_first = sorted(files, key=lambda file: -file.stat().st_mtime)
        found[domain] = [*newest_first, caddy / domain][0]
    return found


def expiry_numbers(
    files: dict[str, Path], dates: dict[str, datetime], certificates: Certificates
) -> list[Number]:
    """A certificate that is missing counts as one that expired in 1970."""
    found = {what: certificates.expiry(file) for what, file in files.items()} | dates
    return [
        Number("vps_expires_seconds", {"what": what}, date.timestamp() if date else 0)
        for what, date in found.items()
    ]
