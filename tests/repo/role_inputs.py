"""What a role is given by its defaults, and what it says about each input."""

from typing import Any

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
from conftest import PROJECT

type Settings = dict[str, Any]


def described(role: str) -> Settings:
    """Example: described("grafana")["grafana_secrets"]["no_log"]"""
    specs = PROJECT / "roles" / role / "meta" / "argument_specs.yml"
    return yaml.safe_load(specs.read_text())["argument_specs"]["main"]["options"]


def given(role: str, settings: Settings) -> Settings:
    """Its inputs for these settings of a config repo. Leaves out what needs other ones."""
    text = (PROJECT / "roles" / role / "defaults" / "main.yml").read_text()
    templar = Templar(DataLoader(), variables=settings)
    found = {}
    for name, value in yaml.safe_load(text).items():
        if any(setting in str(value) for setting in settings):
            found[name] = templar.template(_trusted(value))
    return found


def _trusted(value: Any) -> Any:
    """Ansible only fills in text that it knows to come from the project."""
    if isinstance(value, dict):
        return {name: _trusted(inner) for name, inner in value.items()}
    return trust_as_template(value) if isinstance(value, str) else value
