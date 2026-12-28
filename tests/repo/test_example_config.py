"""S9: people copy examples/config, so it must have the settings the tests prove."""

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import PROJECT

sys.path.append(str(PROJECT / "tests" / "vm"))

import make_config

EXAMPLE = PROJECT / "examples" / "config"
ONLY_FOR_THE_TEST_MACHINES = {"ansible_ssh_common_args"}


def names_in(value: Any) -> Any:
    """Keep the names of the settings and drop their values and the names of people."""
    if isinstance(value, list):
        return [names_in(value[0])]
    if not isinstance(value, dict):
        return ""
    kept = {name: names_in(item) for name, item in value.items()}
    if "people_password_hashes" in kept:
        kept["people_password_hashes"] = ""
    return {k: v for k, v in kept.items() if k not in ONLY_FOR_THE_TEST_MACHINES}


@pytest.fixture(scope="module")
def tested(tmp_path_factory: pytest.TempPathFactory) -> dict[str, make_config.Settings]:
    bench = tmp_path_factory.mktemp("bench")
    return make_config.settings(bench, make_config.new_wireguard_key(), "test")


def test_S9_example_has_the_same_files(tested: dict[str, make_config.Settings]) -> None:
    example = {
        str(file.relative_to(EXAMPLE))
        for file in EXAMPLE.rglob("*.yml")
        if ".github" not in file.parts
    }
    assert example == set(tested)


def test_S9_example_has_the_same_settings(
    tested: dict[str, make_config.Settings],
) -> None:
    for file, settings in tested.items():
        example = yaml.safe_load((EXAMPLE / Path(file)).read_text())
        assert names_in(example) == names_in(settings), file
