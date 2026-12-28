"""A4: a restart that an interrupted run lost is repeated by the next run."""

from typing import Any

import yaml
from conftest import PROJECT

ROLES = PROJECT / "roles"


def names_it_answers_to(handler: dict[str, Any]) -> set[str]:
    topics = handler.get("listen", [])
    return {handler["name"], *([topics] if isinstance(topics, str) else topics)}


def test_A4_the_tunnel_restarts_last() -> None:
    """When its new settings are wrong, no later restart can reach the server."""
    play = yaml.safe_load((PROJECT / "playbooks/site.yml").read_text())[0]
    roles = [entry["role"] for entry in play["roles"]]
    # ssh_lockdown proves the login. Roles after it restart nothing that a login needs.
    before_the_proof = roles[: roles.index("ssh_lockdown")]
    restarting = [r for r in before_the_proof if (ROLES / r / "handlers").exists()]
    assert restarting[-1] == "wireguard", restarting


def test_A4_every_handler_is_repeated_after_an_interrupted_run() -> None:
    settings = yaml.safe_load((ROLES / "unfinished_run/vars/main.yml").read_text())
    repeated = set(settings["__unfinished_run_handlers"])
    files = list(ROLES.glob("*/handlers/main.yml"))
    assert files, "found no handlers, so this test checks nothing"
    for file in files:
        for handler in yaml.safe_load(file.read_text()):
            assert (
                names_it_answers_to(handler) & repeated
            ), f"add '{handler['name']}' to roles/unfinished_run/vars/main.yml"
