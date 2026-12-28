"""The two apps in the config repo of the test machines (PRD phase 2: "Two apps run").

blog uses everything an app file offers. shop uses only what is required.
"""

import secrets
from pathlib import Path
from typing import Any

PROGRAM = Path(__file__).with_name("reporting_app.py")
# A public image plus a program on its command line, so the tests need no registry.
IMAGE = (
    "docker.io/library/python:3.14-alpine"
    "@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193"
)

type Settings = dict[str, Any]


def smallest_app(domain: str) -> Settings:
    return {
        "image": IMAGE,
        "domains": [domain],
        "port": 8080,
        "health": "/healthz",
        "user": 1000,
        "memory": "64m",
        "cpus": 0.5,
        "processes": 50,
        "command": ["python3", "-c", PROGRAM.read_text()],
    }


def blog() -> Settings:
    worker = ["python3", "-c", PROGRAM.read_text(), "worker"]
    return {
        **smallest_app("blog.example.com"),
        "writable": ["/data"],
        "scratch": ["/var/cache/blog"],
        "environment": {"GREETING": "hello $USER"},
        "secrets": ["mail_password"],
        "needs": {
            "postgres": {"memory": "256m"},
            "redis": {"memory": "64m"},
            "clickhouse": {"memory": "512m", "cpus": 1},
        },
        "workers": {
            "mailer": {
                "command": worker,
                "memory": "64m",
                "cpus": 0.25,
                "processes": 50,
            }
        },
        "upload_limit": "1MB",
        "response_timeout": "30s",
    }


def blog_secrets() -> Settings:
    names = [
        "mail_password",
        "postgres_password",
        "redis_password",
        "clickhouse_password",
    ]
    return {name: secrets.token_hex(24) for name in names}


def files(server: str) -> dict[str, Settings]:
    """Every app file of one server, before encryption."""
    return {
        f"apps/{server}/blog.yml": blog(),
        f"apps/{server}/blog.sops.yml": blog_secrets(),
        f"apps/{server}/shop.yml": smallest_app("shop.example.com"),
    }
