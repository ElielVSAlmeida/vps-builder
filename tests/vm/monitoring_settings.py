"""The monitoring part of the test config, and the keys of its stand-in for Grafana Cloud."""

import base64
import secrets
from pathlib import Path
from typing import Any

SENDING = "https://192.0.2.20:7080"
type Settings = dict[str, Any]


def fresh() -> Settings:
    """Port 2300 of this computer leads to the machine outside: see tests/vm/start."""
    return {
        "monitoring": {
            "email": "owner@example.com",
            "grafana_url": "https://localhost:2300",
            "checks_url": "https://localhost:2300/checks",
            "checks_from": "Frankfurt",
            "metrics": {"url": f"{SENDING}/api/prom/push", "user": "1"},
            "logs": {"url": f"{SENDING}/loki/api/v1/push", "user": "2"},
        },
        "monitoring_server_token": f"glc_{secrets.token_hex(20)}",
        "monitoring_grafana_token": f"glsa_{secrets.token_hex(20)}",
        "monitoring_checks_token": secrets.token_hex(20),
        "monitoring_heartbeat_url": f"https://192.0.2.20:7090/{secrets.token_hex(16)}",
    }


def login(user: str, password: str) -> str:
    return base64.b64encode(f"{user}:{password}".encode()).decode()


def save_keys(bench: Path, values: Settings) -> None:
    """For the machine outside. Example: save_keys(bench, fresh())"""
    token = values["monitoring_server_token"]
    lines = {
        "GF_SECURITY_ADMIN_PASSWORD": secrets.token_hex(16),
        "NUMBERS_LOGIN": login("1", token),
        "LINES_LOGIN": login("2", token),
        "GRAFANA_TOKEN": values["monitoring_grafana_token"],
        "CHECKS_TOKEN": values["monitoring_checks_token"],
    }
    text = "".join(f"{name}={value}\n" for name, value in lines.items())
    (bench / "grafana.env").write_text(text)
