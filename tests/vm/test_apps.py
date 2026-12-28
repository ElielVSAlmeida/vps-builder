"""C2 to C4, N6, N8, S2: what the two test apps can and cannot do, and how they change.

The blog uses every adaptor in roles/apps/adaptors, so a new one is tested here too.
Needs the test machines: tests/vm/start
"""

import json
import secrets
from pathlib import Path
from typing import Any

import bench
import probe
import pytest
import sample_apps
import yaml
from test_websites import report

pytestmark = pytest.mark.usefixtures("installed_server")

BLOG = "apps/web1/blog.yml"
SHOP = "apps/web1/shop.yml"
SECRETS = "apps/web1/blog.sops.yml"
ADAPTORS = sample_apps.adaptors()
INTERNET = "192.0.2.20 8443"


def test_S2_app_reads_its_own_secrets_and_writes_only_where_it_may() -> None:
    seen = report()
    names = {f"{name}_password" for name in ("mail", *ADAPTORS)}
    assert seen["secrets"].keys() == names
    assert all(len(value) == 48 for value in seen["secrets"].values())
    assert seen["greeting"] == "hello $USER"
    writable = {folder for folder, possible in seen["writes"].items() if possible}
    assert writable == {"/tmp", "/data", "/var/cache/blog"}
    assert "/" in seen["writes"], "NOT TESTED: it did not try the rest of the disk"


def test_C4_worker_runs_next_to_the_app() -> None:
    assert 0 <= report()["worker"] < 5, "seconds since its last sign of life"


def test_N6_N8_app_reaches_only_its_own_databases_and_the_internet() -> None:
    """Something listens on every one of these, so "not reached" means "stopped"."""
    laptop = "10.90.0.2"
    listen = f"python3 -m http.server --bind {laptop} 9000"
    bench.outside(f"sudo systemd-run --unit=laptop {listen}").check_returncode()
    listening = f"curl -s --retry 5 --retry-connrefused -o /dev/null {laptop}:9000"
    assert bench.as_root(f"{listening} && echo yes") == "yes\n", "NOT TESTED"
    shop = json.loads(bench.as_root("docker inspect app-shop-web-1"))[0]
    address = shop["NetworkSettings"]["Networks"]["app-shop_edge"]["IPAddress"]
    own = [f"{name}:{adaptor['port']}" for name, adaptor in ADAPTORS.items()]
    allowed = [*own, INTERNET.replace(" ", ":")]
    stopped = [f"{laptop}:9000", f"{address}:8080", "10.90.0.1:22", "172.17.0.1:22"]
    seen = report(*allowed, *stopped)["reaches"]
    assert {target for target, reached in seen.items() if reached} == set(allowed)


@pytest.mark.parametrize("name", ADAPTORS)
def test_N6_database_has_no_internet_and_keeps_its_data_on_the_server(
    name: str,
) -> None:
    """A second container borrows its network, because its image may have no tools."""
    knock = f"docker run --rm --network container:{{}} {probe.LIMITS} {probe.IMAGE} nc -z -w 3 {INTERNET}"
    try_it = f"{knock} && echo reached || echo stopped"
    assert bench.as_root(try_it.format("app-blog-web-1")) == "reached\n", "NOT TESTED"
    assert bench.as_root(try_it.format(f"app-blog-{name}-1")) == "stopped\n"
    assert bench.as_root(f"ls -A /srv/apps/blog/data/{name}"), "data is kept elsewhere"


def change_password(config: Path, name: str, password: str) -> None:
    file = config / SECRETS
    sops = [".tools/sops", "--config", str(config / ".sops.yaml")]
    bench.run(*sops, "decrypt", "--in-place", str(file)).check_returncode()
    values = yaml.safe_load(file.read_text())
    file.write_text(yaml.safe_dump({**values, f"{name}_password": password}))
    bench.run(*sops, "encrypt", "--in-place", str(file)).check_returncode()


def lets_in(name: str, password: str) -> bool:
    there = f"docker exec --env PASSWORD={password} app-blog-{name}-1 sh -c"
    login = ADAPTORS[name]["login"].replace("'", "'\\''")
    return "yes" in bench.as_root(f"{there} '{login}' >/dev/null 2>&1 && echo yes || :")


def test_S4_C4_new_passwords_and_a_removed_app(tmp_path: Path) -> None:
    """One run for both, because each run takes minutes."""
    old = report()["secrets"]
    new = {name: secrets.token_hex(24) for name in ADAPTORS}
    psql = "docker exec app-blog-postgres-1 psql -U app -Atc"
    bench.as_root(f"{psql} 'CREATE TABLE kept (id int)'")
    config = bench.config_with(tmp_path, BLOG, lambda app: app.update(cpus=0.4))
    for name, password in new.items():
        change_password(config, name, password)
    (config / SHOP).unlink()
    # --diff prints what changes in each file, and must leave out the secrets.
    result = bench.apply("--tags", "apps", "--diff", config=config)
    assert result.returncode == 0, result.stdout[-3000:]

    for name, password in new.items():
        assert password not in result.stdout
        assert lets_in(name, password), f"{name} refuses the new password"
        assert not lets_in(name, old[f"{name}_password"]), f"{name} takes the old one"
        assert report()["secrets"][f"{name}_password"] == password
    assert "kept" in bench.as_root(f"{psql} '\\dt'"), "the database lost its data"

    assert "app-shop" not in bench.as_root("docker ps -a; docker network ls")
    assert bench.as_root("ls -A /srv/apps/shop") == "data\n"
    checks = bench.verify("-k", "C4 or W1 or S2 or right_password", config=config)
    assert checks.returncode == 0, checks.stdout[-3000:]


def never_answers(app: dict[str, Any]) -> None:
    app["command"] = ["python3", "-c", "print('no database host set', flush=True)"]


def test_C4_app_that_does_not_start_is_named_with_its_log(tmp_path: Path) -> None:
    config = bench.config_with(tmp_path, SHOP, never_answers)
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode != 0
    assert "App 'shop' did not start" in result.stdout
    assert "no database host set" in result.stdout
    assert report()["worker"], "the other app must keep running"
