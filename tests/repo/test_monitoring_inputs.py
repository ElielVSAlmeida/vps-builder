"""M1, M2: the monitoring roles accept every setting, and hide only what is secret."""

import json

import monitoring_settings
import role_inputs
from ansible.module_utils.common.arg_spec import ArgumentSpecValidator


def test_M1_the_collector_accepts_every_monitoring_setting() -> None:
    """A setting that only Grafana needs, checks_from, once stopped every first install."""
    given = role_inputs.given("collector", monitoring_settings.fresh())
    assert "collector_token" in given, "this test checks nothing"
    options = role_inputs.described("collector")
    checked = ArgumentSpecValidator({name: options[name] for name in given})
    assert checked.validate(given).error_messages == []


def test_M2_only_secrets_of_grafana_are_hidden() -> None:
    """Ansible removes hidden values from everything it says later, also "web1" and "1"."""
    settings = monitoring_settings.fresh()
    secret = {value for value in settings.values() if isinstance(value, str)}
    assert len(secret) == 4, "expected three tokens and the address of the heartbeat"
    given = role_inputs.given("grafana", settings | {"groups": {"servers": ["web1"]}})
    options = role_inputs.described("grafana")
    hidden = [given[name] for name in given if options[name].get("no_log")]
    shown = [given[name] for name in given if not options[name].get("no_log")]
    assert {value for group in hidden for value in group.values()} <= secret
    assert [value for value in secret if value in json.dumps(shown)] == []
    assert "web1" in json.dumps(shown)
