"""P1, C6, C5, P9: the scripts of the shared workflow, and the server that believes them.

web1 also plays GitHub's machine, because it has Docker. The rest of the workflow only
runs on GitHub. Needs the test machines: tests/vm/start
"""

import base64
import shlex
from pathlib import Path

import bench
import releases

SCRIPTS = bench.PROJECT / "deploy-workflow"
FOLDER = "/opt/workflow"
# From 2019. CVE-2019-14697 and CVE-2021-36159 are critical, and later versions fix them.
OLD_IMAGE = (
    "docker.io/library/alpine"
    "@sha256:97a042bf09f1bf78c8cf3dcebef94614f2b95fa2f988a5c07314031bc2570c7a"
)


def put_scripts_on_web1() -> None:
    lines = [f"set -e; umask 022; mkdir -p {FOLDER} && cd {FOLDER}"]
    for name in ("tools", "scan", "sign", "promote"):
        content = base64.b64encode((SCRIPTS / name).read_bytes()).decode()
        lines.append(f"echo {content} | base64 -d > {name}; chmod 0755 {name}")
    # GitHub's machines have both. The server's rules about versions (H2) refuse the first.
    without_rules = "-o Dir::Etc::PreferencesParts=/var/empty"
    lines.append(f"apt-get install -qy {without_rules} docker-buildx-plugin jq")
    bench.as_root("\n".join(lines))


def script(command: str, key: str = "blog") -> tuple[int, str]:
    """Run one of them with a private key. Returns the exit code and what it said."""
    secret = f'SIGNING_KEY="$(cat {releases.FOLDER}/{key}.pem)"' if key else ""
    run = f"cd {FOLDER} && HOME=/root {secret} ./{command} 2>&1"
    said = bench.as_root(f"code=0; ({run}) || code=$?; echo $code")
    text, _, code = said.rstrip().rpartition("\n")
    return int(code), text


def test_C5_P9_the_server_accepts_what_the_workflow_signs(
    following_server: Path,
) -> None:
    put_scripts_on_web1()
    first = releases.running()
    second = releases.build("commit2")
    image = releases.IMAGE

    code, said = script(f"sign {image} {second} blog release commit2", key="")
    assert code != 0 and "SIGNING_KEY is missing" in said, said
    code, said = script(f"sign {image} {second} blog release commit2")
    assert code == 0, said
    assert "PRIVATE KEY" not in said
    releases.wait_until_running(second, seconds=95)
    releases.look_now()
    assert releases.remembered()["commit"] == "commit2"

    third = releases.build("commit3")
    releases.move_tag("commit3", "staging")
    promote = f"promote {image} blog staging release"
    code, said = script(f"{promote} commit3")
    assert code != 0 and "was not signed for blog and staging" in said, said
    code, said = script(f"sign {image} {third} blog staging commit3")
    assert code == 0, said
    code, said = script(f"{promote} commit3", key="stranger")
    assert code != 0 and "was not signed for blog and staging" in said, said
    code, said = script(f"{promote} commit2")
    assert code != 0 and "is commit commit3, and not commit2" in said, said
    code, said = script(f"{promote} commit")
    assert code != 0 and "expected at least its first 7 characters" in said, said
    releases.look_now()
    assert releases.running() == second, "it went live before anyone promoted it"

    code, said = script(f"{promote} commit3")
    assert code == 0, said
    releases.wait_until_running(third, seconds=95)
    releases.look_now()
    assert releases.remembered()["commit"] == "commit3"
    assert first not in (second, third)
    left = bench.as_root("find /tmp -name 'app.pem' -o -name 'app.key'")
    assert left == "", "a private key was left behind"


def test_C6_an_image_with_a_critical_flaw_is_not_released(
    installed_server: None,
) -> None:
    """The image that passes has nothing in it, so no new flaw can fail this test."""
    put_scripts_on_web1()
    bench.as_root(
        f"""set -e; docker pull --quiet {OLD_IMAGE}
        docker tag {OLD_IMAGE} example/old:1
        printf 'FROM scratch\\nLABEL empty=yes\\n' | docker build --tag example/empty:1 -"""
    )
    code, said = script("scan example/empty:1", key="")
    assert code == 0, said
    code, said = script("scan example/old:1", key="")
    assert code == 1 and "CVE-2019-14697" in said, said
    assert "has a critical flaw that has a fix" in said
    code, said = script(f"scan {shlex.quote('example/is-not-there:1')}", key="")
    assert code == 1 and "nobody knows whether the image is safe" in said, said
