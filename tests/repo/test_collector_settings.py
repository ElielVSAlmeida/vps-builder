"""M1: the collector accepts the monitoring settings that a config repo can have."""

import monitoring_settings
import yaml
from ansible.module_utils.common.arg_spec import ArgumentSpecValidator
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
from conftest import PROJECT

COLLECTOR = PROJECT / "roles" / "collector"


def test_M1_the_collector_accepts_every_monitoring_setting() -> None:
    """A setting that only Grafana needs, checks_from, once stopped every first install."""
    defaults = yaml.safe_load((COLLECTOR / "defaults" / "main.yml").read_text())
    asked = {name: text for name, text in defaults.items() if "monitoring" in str(text)}
    assert asked, "found no settings, so this test checks nothing"
    settings = monitoring_settings.fresh()
    templar = Templar(DataLoader(), variables=settings)
    given = {name: templar.template(trust_as_template(asked[name])) for name in asked}
    specs = yaml.safe_load((COLLECTOR / "meta" / "argument_specs.yml").read_text())
    options = specs["argument_specs"]["main"]["options"]
    described = {name: options[name] for name in asked}
    assert ArgumentSpecValidator(described).validate(given).error_messages == []
