"""S5: CI actions are pinned to full commit SHAs, because tags can be moved. And CI runs all."""

import re

import yaml
from conftest import PROJECT

PINNED = re.compile(r"uses: [\w./-]+@[0-9a-f]{40} # v\d")


def test_S5_every_action_is_pinned_to_a_commit() -> None:
    workflows = [
        *(PROJECT / ".github" / "workflows").glob("*.yml"),
        *(PROJECT / "examples" / "config" / ".github" / "workflows").glob("*.yml"),
        *(PROJECT / "deploy-workflow" / ".github" / "workflows").glob("*.yml"),
    ]
    lines = [line for file in workflows for line in file.read_text().splitlines()]
    uses = [line.strip() for line in lines if "uses:" in line]
    assert uses, "no workflow uses an action, so this check proves nothing"
    assert [line for line in uses if not PINNED.search(line)] == []


def test_every_server_test_is_in_exactly_one_part() -> None:
    """GitHub runs the parts side by side, and nobody would miss a file that is in none."""
    workflow = PROJECT / ".github" / "workflows" / "check.yml"
    parts = yaml.safe_load(workflow.read_text())["jobs"]["server"]["strategy"]["matrix"]
    named = [name for part in parts["include"] for name in part["tests"].split()]
    files = (PROJECT / "tests" / "vm").glob("test_*.py")
    assert sorted(named) == sorted(file.stem.removeprefix("test_") for file in files)
