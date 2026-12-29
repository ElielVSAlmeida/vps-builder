"""Writes files that must survive a power cut."""

import os
from pathlib import Path


def write_in_one_step(file: Path, text: str) -> None:
    """Afterwards the file has either all of the new text or all of the old.

    Example: write_in_one_step(app.folder / ".env", "IMAGE_WEB=...")
    """
    new = file.with_name(f"{file.name}.new")
    with open(
        new, "w", opener=lambda path, flags: os.open(path, flags, 0o600)
    ) as open_file:
        open_file.write(text)
        open_file.flush()
        os.fsync(open_file.fileno())
    new.replace(file)
    folder = os.open(file.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)
