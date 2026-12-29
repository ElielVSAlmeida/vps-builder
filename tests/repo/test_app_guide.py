"""The guide for app developers shows what is really tested, and leaves no setting out."""

import re

import pytest
import yaml
from conftest import PROJECT

GUIDE = (PROJECT / "docs/app-guide.md").read_text()
EXAMPLE = PROJECT / "examples/app"
SPEC = yaml.safe_load((PROJECT / "roles/app_config/vars/main.yml").read_text())
ADAPTORS = sorted((PROJECT / "roles/apps/adaptors").glob("*/adaptor.yml"))


@pytest.mark.parametrize("name", ["Dockerfile", "start", "compose.yml"])
def test_C4_guide_shows_the_tested_example(name: str) -> None:
    """People copy the guide alone into the repo of their app, so it quotes these whole."""
    assert (EXAMPLE / name).read_text() in GUIDE


def test_C4_guide_explains_every_setting_of_an_app_file() -> None:
    required = {k for k, v in SPEC["__app_config_app_spec"].items() if "required" in v}
    required.add("image")  # or a release, which has its own part
    optional = SPEC["__app_config_app_spec"].keys() - required
    described = GUIDE.split("### Describe it in `my-servers`")[1].split("\n## ")[0]
    assert set(re.findall(r"^\| `(\w+)` \| `", described, re.M)) == optional
    block = described.split("```yaml\n")[1].split("```")[0]
    assert yaml.safe_load(block).keys() == required


@pytest.mark.parametrize("file", ADAPTORS, ids=lambda file: file.parent.name)
def test_N6_guide_has_the_address_of_every_adaptor(file) -> None:
    name, port = file.parent.name, yaml.safe_load(file.read_text())["port"]
    assert f"| `{name}` | `{name}:{port}`" in GUIDE


def test_N6_example_uses_the_same_database_image_as_the_server() -> None:
    example = yaml.safe_load((EXAMPLE / "compose.yml").read_text())
    adaptor = PROJECT / "roles/apps/adaptors/postgres/adaptor.yml"
    server = yaml.safe_load(adaptor.read_text())
    assert example["services"]["postgres"]["image"] == server["image"]
