"""A mistake in the first run never leaves the server without a way in (A4).

Hardening refuses the provider's account, so your own login must work before that.
Needs the test machines: tests/vm/start
"""

import json
from pathlib import Path
from typing import Any

import bench
import make_config
import pytest

STOPPED_IN_TIME = "Nothing was locked yet"

pytestmark = pytest.mark.usefixtures("fresh_server")


def provider_account_still_works() -> bool:
    return bench.ssh(bench.PUBLIC, "sudo --non-interactive true").returncode == 0


def key_of_another_computer(everyone: dict[str, Any]) -> None:
    """A real key, but this computer does not have its private half."""
    alice = everyone["people"][0]
    laptop, phone = alice["devices"]
    laptop["ssh_key"] = phone["ssh_key"]
    alice["devices"] = [laptop]


def test_A4_wrong_ssh_key_keeps_the_provider_account(tmp_path: Path) -> None:
    config = bench.config_with(tmp_path, "group_vars/all.yml", key_of_another_computer)
    result = bench.apply(config=config)
    assert result.returncode != 0
    assert provider_account_still_works(), "locked out"
    assert STOPPED_IN_TIME in result.stdout


def test_A4_wrong_password_hash_can_be_corrected() -> None:
    hashes = {name: make_config.password_hash("mistake") for name in ("alice", "bob")}
    wrong = ("-e", json.dumps({"people_password_hashes": hashes}))
    result = bench.apply(*wrong)
    assert result.returncode != 0
    assert provider_account_still_works(), "locked out"
    assert STOPPED_IN_TIME in result.stdout

    corrected = bench.apply("--tags", "access")
    assert corrected.returncode == 0, corrected.stdout[-3000:]
    assert bench.as_root("id -u").strip() == "0"
