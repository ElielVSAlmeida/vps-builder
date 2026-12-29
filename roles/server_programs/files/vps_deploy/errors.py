"""What can go wrong with a deploy."""

from vps_backup.errors import BackupError


class DeployError(BackupError):
    """Its message is for the operator, and never holds a secret.

    A kind of BackupError, because a deploy also runs parts of the backup program.
    """
