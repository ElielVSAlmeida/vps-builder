"""P8, P9: visitors split between two versions, and a private copy to try them first.

Needs the test machines: tests/vm/start
"""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import ab_tests
import bench
import releases
import yaml
from watched import wait_for_heartbeat

BLOG = "https://blog.example.com"
STAGING = "https://staging.example.com"
IN_B = ("--cookie", "theme=dark; ab_checkout=b")
IN_A = ("--cookie", "ab_checkout=a")
IN_NEW = ("--cookie", "ab_checkout=new")


def visits(address: str, count: int, *options: str) -> list[dict[str, Any]]:
    """What the app said to each visit, and the version in the cookie that came along."""
    shown = ("--write-out", "\\n%{http_code} %header{set-cookie}\\n")
    pages = f"{address}/report?visit=[1-{count}]"
    result = bench.fetch(pages, "--silent", *shown, *options)
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line]
    seen = []
    for said, answer in zip(lines[::2], lines[1::2], strict=True):
        status, _, cookie = answer.partition(" ")
        assert status == "200", answer
        seen.append({**json.loads(said), "cookie": cookie})
    return seen


def status(address: str, *options: str) -> str:
    """Without following a redirect."""
    shown = ("-o", "/dev/null", "-w", "%{http_code}")
    return bench.fetch(address, *shown, *options).stdout


def test_P8_new_visitors_are_split_and_returning_ones_keep_their_version(
    split_server: Path,
) -> None:
    new = visits(BLOG, 1000)
    count = Counter(visit["version"] for visit in new)
    print(f"of 1000 new visitors: {dict(count)}")
    assert count["a"] + count["b"] == 1000
    assert 140 < count["b"] < 260, "expected about 200"
    for visit in new:
        assert visit["cookie"].startswith(f"ab_checkout={visit['version']}; Path=/;")
        assert "Secure; HttpOnly; SameSite=Lax" in visit["cookie"]

    for cookie, version, color in ((IN_A, "a", None), (IN_B, "b", "red")):
        for visit in visits(BLOG, 50, *cookie):
            told = (visit["test"], visit["version"], visit["color"], visit["cookie"])
            assert told == ("checkout", version, color, "")
            assert visit["greeting"] == "hello $USER", "a setting for both is missing"
    made_up = visits(BLOG, 5, "--cookie", "ab_checkout=z")
    assert all(visit["cookie"] for visit in made_up), "an unknown version was kept"
    check_that_everything_is_well(split_server)


def check_that_everything_is_well(config: Path) -> None:
    wait_for_heartbeat()
    passed = bench.verify(config=config)
    assert passed.returncode == 0, passed.stdout[-3000:]
    again = bench.apply("--tags", "apps", config=config)
    assert again.returncode == 0, again.stdout[-3000:]
    assert "changed=0" in again.stdout, again.stdout[-3000:]


def test_P8_a_broken_release_of_one_version_leaves_the_other_alone(
    split_server: Path,
) -> None:
    first, second = releases.running(), releases.running("web-b")
    started = "docker inspect --format '{{.State.StartedAt}}' app-blog-web-1"
    before = bench.as_root(started)
    bad = releases.publish(4, releases.NEVER_ANSWERS, tag="release-b")
    releases.wait_until_running(bad, seconds=95, service="web-b")
    with ThreadPoolExecutor() as pool:
        back = pool.submit(releases.wait_until_running, second, 120, "web-b")
        while not back.done():  # its visitors see version a meanwhile
            visits(BLOG, 5, *IN_B)
            visits(BLOG, 5, *IN_A)
        print(f"back after {back.result():.0f}s")
    releases.look_now()
    problem = releases.remembered("release-b")["problem"]
    assert "web-b did not answer 200 at /healthz" in problem
    assert releases.remembered("release")["problem"] is None
    assert bench.as_root(started) == before, "version a was replaced too"

    third = releases.publish(5, tag="release-b")
    releases.wait_until_running(third, seconds=95, service="web-b")
    result = bench.run("bin/rollback", str(split_server), "web1", "blog", "b")
    assert result.returncode == 0, result.stdout[-3000:]
    assert releases.running("web-b") == second
    assert releases.running() == releases.running("mailer") == first


def test_P8_the_winner_goes_to_everyone_without_a_cookie(
    split_server: Path, tmp_path: Path
) -> None:
    """The way to end a test, and to give a whole country one version."""
    winner = releases.running("web-b")
    bench.run("cp", "-r", f"{split_server}/.", str(tmp_path)).check_returncode()
    file = tmp_path / ab_tests.BLOG
    blog = yaml.safe_load(file.read_text())
    blog["ab_test"]["versions"] = [{**ab_tests.versions(20)[1], "share": 100}]
    file.write_text(yaml.safe_dump(blog, sort_keys=False))
    result = bench.apply("--tags", "apps", config=tmp_path)
    assert result.returncode == 0, result.stdout[-3000:]

    told = {(v["version"], v["color"], v["cookie"]) for v in visits(BLOG, 20, *IN_A)}
    assert told == {("b", "red", "")}
    assert releases.running() == releases.running("mailer") == winner
    assert releases.running("web-b") == "", "the container of the test is still there"


def test_P9_staging_is_private_and_shows_the_version_that_you_choose(
    split_server: Path,
) -> None:
    for page in ("/", "/healthz", "/.ab/new"):
        assert status(STAGING + page) == "401", page
    wrong = ("--user", "owner:wrong-password")
    assert status(f"{STAGING}/healthz", *wrong) == "401"

    chosen = bench.fetch(f"{STAGING}/.ab/new", "--include", *ab_tests.LOGIN).stdout
    assert chosen.startswith("HTTP/2 303"), chosen
    cookies = [n for n in chosen.lower().splitlines() if n.startswith("set-cookie")]
    assert len(cookies) == 1 and "ab_checkout=new;" in cookies[0], cookies
    for cookie, version in ((IN_A, "a"), (IN_NEW, "new")):
        for visit in visits(STAGING, 5, *cookie, *ab_tests.LOGIN):
            assert visit["version"] == version
            assert visit["login"] is None, "the app was given the password"
    files = bench.as_root("find /srv/apps/blog-staging -name '*login*'")
    assert files == "", "the app was given the hash"
    assert status(f"{BLOG}/.ab/b") == "200", "the real app answers this address itself"
    check_that_removing_it_shows_no_hash(split_server)


def check_that_removing_it_shows_no_hash(config: Path) -> None:
    """It is then only in the old settings of the web server, which a diff shows too."""
    for file in (ab_tests.STAGING, ab_tests.STAGING_SECRETS):
        (config / file).rename(config / Path(file).name)
    preview = bench.apply("--tags", "apps", "--check", "--diff", config=config)
    for file in (ab_tests.STAGING, ab_tests.STAGING_SECRETS):
        (config / Path(file).name).rename(config / file)
    assert preview.returncode == 0, preview.stdout[-3000:]
    assert "Describe the websites" in preview.stdout
    assert "$2a$" not in preview.stdout, "the preview prints the hash of a password"


def test_P9_what_was_tried_on_staging_goes_live_without_a_new_build(
    split_server: Path,
) -> None:
    before = releases.running()
    tried = releases.running(app="blog-staging")
    assert tried not in ("", before), "NOT TESTED: staging runs the same release"
    releases.sign(tried, 6)
    bench.as_root(f"""docker tag {releases.IMAGE}@{tried} {releases.IMAGE}:release
        docker push --quiet {releases.IMAGE}:release""")
    releases.wait_until_running(tried, seconds=95)
