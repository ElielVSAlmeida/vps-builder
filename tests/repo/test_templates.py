"""H1: a second run changes nothing, so a template must always give the same text."""

import re

from conftest import PROJECT

# Ansible builds these from a set, which has another order on every run.
RANDOM_ORDER = re.compile(r"\|\s*(union|intersect|difference|symmetric_difference)\b")
SORTED = re.compile(r"\|\s*(sort|dictsort)\b")


def test_H1_templates_never_depend_on_a_random_order() -> None:
    """It restarted an app and its databases on every second run."""
    templates = list(PROJECT.glob("roles/**/*.j2"))
    assert templates, "found no templates, so this test checks nothing"
    random = [
        f"{template.relative_to(PROJECT)}:{number}: {line.strip()}"
        for template in templates
        for number, line in enumerate(template.read_text().splitlines(), start=1)
        if RANDOM_ORDER.search(line) and not SORTED.search(line)
    ]
    assert random == []
