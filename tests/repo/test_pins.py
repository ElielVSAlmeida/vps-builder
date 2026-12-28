"""S5: collections come from exact commits, because tags and versions can be moved."""

import re

import yaml
from conftest import PROJECT

FULL_COMMIT = re.compile(r"[0-9a-f]{40}")


def test_S5_every_collection_is_pinned_to_a_commit() -> None:
    requirements = yaml.safe_load((PROJECT / "requirements.yml").read_text())
    collections = requirements["collections"]
    assert collections, "no collection is listed, so this check proves nothing"
    loose = [
        entry["name"]
        for entry in collections
        if entry.get("type") != "git"
        or not FULL_COMMIT.fullmatch(str(entry.get("version")))
    ]
    assert loose == []
