"""What every error of this program has in common."""


class BackupError(Exception):
    """Its text goes to the log and to the person who started the command."""
