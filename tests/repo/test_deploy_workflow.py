"""P1, S5, S6: what can be known about the shared deploy workflow without GitHub.

tests/vm/test_deploy_workflow.py runs its scripts. Only GitHub can run the rest.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import PROJECT

FOLDER = PROJECT / "deploy-workflow"
FILES = sorted((FOLDER / ".github" / "workflows").glob("*.yml"))
# An allowed list. A pull request, also one that runs with the repo's own rights, is not on it.
ONLY_BY_THE_OWNER = (
    "github.event_name == 'push' || github.event_name == 'workflow_dispatch'"
)

type Workflow = dict[str, Any]


@pytest.fixture(params=FILES, ids=lambda file: file.name)
def workflow(request: pytest.FixtureRequest) -> Workflow:
    file: Path = request.param
    return yaml.safe_load(file.read_text())


def readme_workflows() -> list[Workflow]:
    """The ones that the README tells people to copy."""
    blocks = re.findall(
        r"^( *)```yaml\n(.*?)^\1```",
        (FOLDER / "README.md").read_text(),
        re.DOTALL | re.MULTILINE,
    )
    found = [yaml.safe_load(text) for _, text in blocks]
    return [values for values in found if "jobs" in values]


def test_S6_a_pull_request_reaches_no_secret_and_publishes_nothing(
    workflow: Workflow,
) -> None:
    for name, job in workflow["jobs"].items():
        steps = [job] if job.get("if") == ONLY_BY_THE_OWNER else job["steps"]
        for step in steps:
            if step.get("if") == ONLY_BY_THE_OWNER:
                continue
            text = yaml.safe_dump(step)
            for forbidden in ("secrets.", "github.token", "docker login", "push"):
                assert forbidden not in text, f"{name}: {step.get('name')}"


def test_P1_the_signing_key_is_never_where_the_apps_code_runs(
    workflow: Workflow,
) -> None:
    for name, job in workflow["jobs"].items():
        text = yaml.safe_dump(job)
        if "secrets.signing_key" in text:
            assert "inputs.test" not in text and "docker build" not in text, name


def test_S5_jobs_get_only_the_rights_they_need(workflow: Workflow) -> None:
    assert workflow["permissions"] == {}
    for name, job in workflow["jobs"].items():
        assert job["permissions"] == {"contents": "read", "packages": "write"}, name
        assert job["timeout-minutes"] <= 30, name


def test_S5_no_input_can_become_a_command(workflow: Workflow) -> None:
    """GitHub pastes ${{ }} into a script before the shell sees it."""
    steps = [step for job in workflow["jobs"].values() for step in job["steps"]]
    scripts = [step["run"] for step in steps if "run" in step]
    assert scripts, "no script was found, so this check proves nothing"
    assert [script for script in scripts if "${{" in script] == []


def test_P1_the_order_is_test_build_scan_publish_sign() -> None:
    release = yaml.safe_load((FILES[1]).read_text())
    assert FILES[1].name == "release.yml"
    text = "\n".join(step.get("run", "") for step in release["jobs"]["build"]["steps"])
    order = ['bash -euo pipefail -c "$TEST"', "docker build", "workflow/scan", "push"]
    places = [text.index(part) for part in order]
    assert places == sorted(places)
    assert release["jobs"]["sign"]["needs"] == "build"


def test_P1_the_examples_in_the_readme_fit_the_workflows() -> None:
    examples = readme_workflows()
    assert len(examples) == 2
    for example in examples:
        (job,) = example["jobs"].values()
        file = job["uses"].split("@")[0].removeprefix("YOU/deploy-workflow/")
        called = yaml.safe_load((FOLDER / file).read_text())[True]["workflow_call"]
        required = {n for n, i in called["inputs"].items() if i.get("required")}
        assert required <= job["with"].keys() <= called["inputs"].keys()
        assert job["secrets"].keys() == called["secrets"].keys()
        assert example["permissions"] == {"contents": "read", "packages": "write"}
        assert "concurrency" in example, "an older release could finish last"
