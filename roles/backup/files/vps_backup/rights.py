"""Tries what a stolen key could do: delete a file for good (B3)."""

import re
from urllib.parse import urlsplit

from vps_backup.programs import Programs
from vps_backup.storage import StorageError

REFUSED = "403"
DELETED = "204"


def region(address: str) -> str:
    """The storage checks it as part of the signature.

    Example: region("https://s3.eu-central-003.backblazeb2.com/web1") == "eu-central-003"
    """
    named = re.match(r"s3[.-]([a-z0-9-]+)\.[a-z]", urlsplit(address).netloc)
    return named[1] if named else "us-east-1"


class Bucket:
    """Plain requests to the storage, which restic does not offer."""

    def __init__(self, environment: dict[str, str], programs: Programs) -> None:
        self._address = environment["RESTIC_REPOSITORY"].removeprefix("s3:")
        self._programs = programs
        key = (
            f"{environment['AWS_ACCESS_KEY_ID']}:{environment['AWS_SECRET_ACCESS_KEY']}"
        )
        authority = environment.get("RESTIC_CACERT")
        trust = f'cacert = "{authority}"\n' if authority else ""
        # Through its input, because everyone on the server can see a command.
        self._settings = f'user = "{key}"\n{trust}'

    def request(self, path: str, *options: str) -> str:
        """Example: bucket.request("note", "--head")"""
        signed = ["--aws-sigv4", f"aws:amz:{region(self._address)}:s3"]
        quiet = ["--silent", "--show-error", "--max-time", "60", "--config", "-"]
        address = f"{self._address.rstrip('/')}/{path}"
        command = ["curl", *quiet, *signed, *options, address]
        answer = self._programs.run(command, {}, self._settings)
        if answer.returncode != 0:
            raise StorageError(f"curl failed: {answer.stderr.strip()}")
        return answer.stdout


def can_delete(environment: dict[str, str], programs: Programs) -> bool:
    """Upload a small file and try to delete it for good, not only hide it."""
    bucket = Bucket(environment, programs)
    headers = bucket.request(
        "delete-test", "--fail", "--upload-file", "/etc/hostname", "--dump-header", "-"
    )
    version = re.search(r"^x-amz-version-id:\s*(\S+)", headers, re.I | re.M)
    if not version:
        raise StorageError("the storage keeps no old versions, so hiding would delete")
    status = ["--output", "/dev/null", "--write-out", "%{http_code}"]
    delete = ["--request", "DELETE", *status]
    answer = bucket.request(f"delete-test?versionId={version[1]}", *delete)
    if answer not in (REFUSED, DELETED):
        raise StorageError(f"deleting a file was answered with {answer}, expected 403")
    bucket.request("delete-test", *delete)
    return answer == DELETED
