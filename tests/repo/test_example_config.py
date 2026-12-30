"""S9: people copy these examples, so they must have the settings the tests prove."""

import re
from typing import Any

import pytest
import yaml
from conftest import PROJECT

import make_config

EXAMPLE_CONFIG = PROJECT / "examples" / "config"
EXAMPLE_APP = PROJECT / "examples" / "app" / "deploy"
ONLY_FOR_THE_TEST_MACHINES = {
    "ansible_ssh_common_args",
    "cloudflare_addresses",
    "web_acme_directory",
    "web_acme_root",
    "backup_storage_ca",
    "monitoring_ca",
}
# Not in the example config, because a file without a setting cannot be encrypted.
MONITORING = "group_vars/all.sops.yml"
EXAMPLE_MONITORING = PROJECT / "examples" / "monitoring" / "all.sops.yml"
# Commented out in the example, because a server without apps does not need them.
WAITS_FOR_THE_FIRST_APP = re.compile(r"^# ((?:  )?(?:- \{|[a-z_]+: ?).*)$", re.M)
NOT_IN_THE_TEST_CONFIG = {"registry_logins"}  # tests/vm/test_example_app.py adds it


def names_in(value: Any) -> Any:
    """Keep the names of the settings and drop their values and the names of people."""
    if isinstance(value, list):
        return [names_in(value[0])]
    if not isinstance(value, dict):
        return ""
    kept = {name: names_in(item) for name, item in value.items()}
    if "people_password_hashes" in kept:
        kept["people_password_hashes"] = ""
    if "environment" in kept:
        kept["environment"] = ""
    return {k: v for k, v in kept.items() if k not in ONLY_FOR_THE_TEST_MACHINES}


@pytest.fixture(scope="module")
def tested(tmp_path_factory: pytest.TempPathFactory) -> dict[str, make_config.Settings]:
    bench = tmp_path_factory.mktemp("bench")
    key = make_config.new_wireguard_key()
    return make_config.settings(bench, key, "test", "test authority")


def test_S9_example_has_the_same_files(tested: dict[str, make_config.Settings]) -> None:
    """A new config repo starts without apps. The guide tells how to add one."""
    example = {
        str(file.relative_to(EXAMPLE_CONFIG))
        for file in EXAMPLE_CONFIG.rglob("*.yml")
        if ".github" not in file.parts
    }
    assert {*example, MONITORING} == {f for f in tested if not f.startswith("apps/")}


def test_S9_example_has_the_same_settings(
    tested: dict[str, make_config.Settings],
) -> None:
    for file, settings in tested.items():
        if file.startswith("apps/"):
            continue
        place = EXAMPLE_MONITORING if file == MONITORING else EXAMPLE_CONFIG / file
        text = place.read_text()
        if file.endswith(".sops.yml"):
            text = WAITS_FOR_THE_FIRST_APP.sub(r"\1", text)
        example = yaml.safe_load(text)
        for name in NOT_IN_THE_TEST_CONFIG:
            example.pop(name, None)
        assert names_in(example) == names_in(settings), file


def test_S9_example_works_before_the_first_app() -> None:
    """What is commented out would otherwise be refused as placeholders."""
    text = (EXAMPLE_CONFIG / "host_vars/web1/secrets.sops.yml").read_text()
    assert yaml.safe_load(text).keys() == {
        "wireguard_private_key",
        "people_password_hashes",
    }


def test_S9_example_app_uses_settings_that_are_tested(
    tested: dict[str, make_config.Settings],
) -> None:
    """The test app uses every adaptor there is, and the example may show only some."""
    example = yaml.safe_load((EXAMPLE_APP / "blog.yml").read_text())
    blog = tested["apps/web1/blog.yml"]
    assert example.pop("needs").keys() <= blog["needs"].keys()
    assert names_in(example) == names_in({k: blog[k] for k in blog if k != "needs"})


def test_S9_example_app_has_a_place_for_each_secret() -> None:
    example = yaml.safe_load((EXAMPLE_APP / "blog.yml").read_text())
    values = yaml.safe_load((EXAMPLE_APP / "blog.sops.yml").read_text())
    passwords = {f"{need}_password" for need in example["needs"]}
    assert values.keys() == {*example["secrets"], *passwords}
