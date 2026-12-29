"""Writes what the collector reads."""

from pathlib import Path


def write(file: Path, text: str) -> None:
    """In one step, so nobody reads half of it. It is in memory, so nothing survives a
    power cut anyway.

    Example: write(Path("/run/vps-metrics/server.prom"), as_text(numbers))
    """
    new = file.with_name(f".{file.name}.new")
    new.write_text(text)
    new.chmod(0o644)
    new.replace(file)
