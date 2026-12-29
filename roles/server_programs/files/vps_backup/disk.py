"""How much room there is. A full disk stops every app on the server."""

import os
import shutil
from pathlib import Path


def free_space(folder: Path) -> int:
    """In bytes, on the disk that has the folder."""
    return shutil.disk_usage(folder).free


def used_space(folder: Path) -> int:
    """In bytes. Files of a database that runs can disappear while they are counted."""
    total = 0
    for place, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(place, name)).st_blocks * 512
            except FileNotFoundError:
                continue
    return total


def compared(free: int, needed: int) -> str:
    """For an error message. Example: compared(5 * 2**20, 2**30)"""
    return f"{free // 2**20} MB free, expected {needed // 2**20} MB"
