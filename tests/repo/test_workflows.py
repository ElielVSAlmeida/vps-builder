"""S5: CI actions are pinned to full commit SHAs, because tags can be moved."""

import re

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
