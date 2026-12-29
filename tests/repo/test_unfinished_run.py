"""A4: a restart that an interrupted run lost is repeated by the next run."""

from typing import Any

import yaml
from conftest import PROJECT

ROLES = PROJECT / "roles"


def names_it_answers_to(handler: dict[str, Any]) -> set[str]:
    topics = handler.get("listen", [])
    return {handler["name"], *([topics] if isinstance(topics, str) else topics)}


def test_A4_the_tunnel_restarts_last() -> None:
    """When its new settings are wrong, no later restart can reach the server.

    When they are right, it still needs up to 15 seconds, and Ansible gives up after 12.
    Handlers of all roles run together, also those of roles that come much later.
    """
    play = yaml.safe_load((PROJECT / "playbooks/site.yml").read_text())[0]
    roles = [entry["role"] for entry in play["roles"]]
    restarting = [role for role in roles if (ROLES / role / "handlers").exists()]
    assert restarting[-1] == "wireguard", restarting


def test_A4_no_later_copy_of_a_handler_restarts_after_the_tunnel() -> None:
    """import_role adds the handlers of its role again at the end, and the last copy wins."""
    play = yaml.safe_load((PROJECT / "playbooks/site.yml").read_text())[0]
    tasks = [*play.get("pre_tasks", []), *play["post_tasks"]]
    imported = {
        t["ansible.builtin.import_role"]["name"]
        for t in tasks
        if "ansible.builtin.import_role" in t
    }
    assert imported, "found no import_role, so this test checks nothing"
    restarting = {role for role in imported if (ROLES / role / "handlers").exists()}
    assert restarting == set(), "use include_role for these"


def test_M6_monitoring_that_fails_to_install_stops_nothing_else() -> None:
    """Found on 2026-12-29: it needs downloads. When one failed, the tunnel did not get its
    restart, and deploys stayed away for half an hour, or for good on a new server."""
    play = yaml.safe_load((PROJECT / "playbooks/site.yml").read_text())[0]
    included = [
        task["ansible.builtin.include_role"]["name"]
        for task in play["post_tasks"]
        if "ansible.builtin.include_role" in task
    ]
    watching = ["metrics", "collector", "archive", "grafana"]
    first = included.index("metrics")
    assert included.index("deploys") < first < included.index("unfinished_run")
    assert set(watching) <= set(included[first:])
    assert not {entry["role"] for entry in play["roles"]} & set(watching)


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
