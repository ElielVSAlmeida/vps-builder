"""N6: every folder in roles/apps/adaptors is complete, so a new one needs no other change.

roles/apps/adaptors/README.md explains the settings.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import PROJECT
from vps_backup.settings import FILES

ADAPTORS = PROJECT / "roles/apps/adaptors"
NAMES = sorted(folder.name for folder in ADAPTORS.iterdir() if folder.is_dir())
MEMORY = 1024**3

REQUIRED = {
    "image": str,
    "port": int,
    "user": int,
    "data": str,
    "ready": list,
    "login": str,
    "least_memory": str,
    "processes": int,
    "copy": list,
    "load": list,
    "contents": list,
}
OPTIONAL = {
    "load_while": str,
    "command": list,
    "environment": dict,
    "scratch": list,
    "files": dict,
    "change_password": list,
    "shared_memory": int,
    "open_files": int,
    "stop_seconds": int,
}


def read(name: str) -> dict[str, Any]:
    """The settings, with every calculation from the memory limit replaced by a number."""
    text = (ADAPTORS / name / "adaptor.yml").read_text()
    calculated = re.sub(r"\{\{[^}]*adaptor_memory_bytes[^}]*\}\}", str(MEMORY), text)
    settings: dict[str, Any] = yaml.safe_load(calculated)
    # A template always gives text, and Compose turns this one into a number.
    if "shared_memory" in settings:
        settings["shared_memory"] = int(settings["shared_memory"])
    return settings


def test_N6_there_are_adaptors() -> None:
    assert {"postgres", "redis", "clickhouse"} <= set(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_N6_adaptor_has_every_setting_and_no_unknown_one(name: str) -> None:
    settings = read(name)
    assert REQUIRED.keys() <= settings.keys(), f"missing in {name}"
    assert settings.keys() <= REQUIRED.keys() | OPTIONAL.keys(), f"unknown in {name}"
    kinds = REQUIRED | OPTIONAL
    wrong = {k: v for k, v in settings.items() if not isinstance(v, kinds[k])}
    assert wrong == {}


@pytest.mark.parametrize("name", NAMES)
def test_C3_adaptor_is_pinned_and_never_root(name: str) -> None:
    settings = read(name)
    assert re.fullmatch(r"[^@\s]+:[^@\s]+@sha256:[0-9a-f]{64}", settings["image"])
    assert settings["user"] > 0
    assert re.fullmatch(r"[1-9][0-9]*m", settings["least_memory"])


@pytest.mark.parametrize("name", NAMES)
def test_S2_adaptor_tries_its_password_over_the_network(name: str) -> None:
    login = read(name)["login"]
    assert "$PASSWORD" in login
    assert re.search(rf"\b{name}\b", login), f"must connect to the address {name}"


@pytest.mark.parametrize("name", NAMES)
def test_B1_adaptor_can_be_copied_and_brought_back(name: str) -> None:
    """A database without these would be missing in every backup, and nobody would know."""
    settings = read(name)
    assert settings.get("load_while", "running") in ("running", "stopped")
    assert name != FILES, f"{name} is the name of the app's own files in a backup"


@pytest.mark.parametrize("name", NAMES)
def test_N6_config_files_of_the_adaptor_exist(name: str) -> None:
    listed = set(read(name).get("files", {}))
    present = {file.name for file in (ADAPTORS / name).iterdir()}
    assert present == listed | {"adaptor.yml"}


@pytest.mark.parametrize("setting", sorted(REQUIRED | OPTIONAL))
def test_N6_every_setting_is_explained(setting: str) -> None:
    assert f"| `{setting}` |" in Path(ADAPTORS / "README.md").read_text()
