"""What the role metrics wrote about this server."""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vps_metrics.health import Website

FILE = Path("/etc/vps-metrics/settings.json")


@dataclass(frozen=True)
class Settings:
    """Example: Settings.read(FILE).websites[0].domain"""

    websites: list[Website]
    domains: list[str]
    certificates: dict[str, Path]  # besides those of the websites
    dates: dict[str, datetime]  # of things that end, such as a token

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "Settings":
        dates = values.get("dates", {})
        files = values.get("certificates", {})
        return cls(
            [Website(**site) for site in values["websites"]],
            values.get("domains", []),
            {what: Path(file) for what, file in files.items()},
            {what: datetime.fromisoformat(date) for what, date in dates.items()},
        )

    @classmethod
    def read(cls, file: Path) -> "Settings":
        return cls.parse(json.loads(file.read_text()))
