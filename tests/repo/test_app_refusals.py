"""C4: a mistake in an app file stops bin/apply before it connects to any server.

So these need no test machine. The address in the config belongs to nobody.
"""

import os
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from typing import Any

import make_certificates
import pytest
import yaml
from conftest import PROJECT

import make_config

BLOG = "apps/web1/blog.yml"
SHOP = "apps/web1/shop.yml"
SECRETS = "apps/web1/blog.sops.yml"
SERVER = "host_vars/web1/main.yml"
SERVER_SECRETS = "host_vars/web1/secrets.sops.yml"
MONITORING = "group_vars/all.sops.yml"
CONNECTED = "TASK [connection : "
OWNER_TOKEN = "glsa_" + token_hex(20)
TOO_SHORT = token_hex(8)
WRONG_KIND = "github_pat_" + token_hex(20)
KEY_TEXT = token_hex(32)

type Settings = dict[str, Any]
type Change = Callable[[Settings], Any]


@dataclass(frozen=True)
class Mistake:
    """One wrong value in the file of a working config, and what the message must name."""

    file: str
    change: Change
    named: tuple[str, ...]


def login(registry: str = "ghcr.io", token: str = "ghp_" + token_hex(18)) -> Settings:
    return {"registry": registry, "user": "image-reader", "token": token}


def twin() -> Settings:
    """A second server that uses the bucket of the first one."""
    return {"backup_storage": {"url": f"s3:{make_config.STORAGE_BUCKET}"}}


def key(half: str) -> str:
    """Looks like one half of a signing key. Example: key("PUBLIC")"""
    return f"-----BEGIN {half} KEY-----\n{KEY_TEXT}\n-----END {half} KEY-----\n"


def release(**changed: Any) -> Settings:
    return {"image": "ghcr.io/example/shop", "key": key("PUBLIC"), **changed}


def follow(app: Settings, **changed: Any) -> None:
    """Let an app follow releases instead of a fixed image."""
    app.pop("image")
    app["release"] = release(**changed)


def split(
    app: Settings, shares: dict[str, int], lower: bool = False, **settings: str
) -> None:
    """Start an A/B test. The settings go to each version."""
    versions = [
        {"name": name.lower() if lower else name, "share": share, **settings}
        for name, share in shares.items()
    ]
    app["ab_test"] = {"name": "checkout", "versions": versions}


def expired_certificate() -> str:
    return make_certificates.authority("expired", days=1).pem


MISTAKES = {
    "C3_privileged": Mistake(
        SHOP, lambda app: app.update(privileged=True), ("shop.privileged", "image")
    ),
    "C2_docker_socket": Mistake(
        SHOP,
        lambda app: app.update(volumes=["/var/run/docker.sock:/s"]),
        ("shop.volumes",),
    ),
    "C3_root": Mistake(SHOP, lambda app: app.update(user=0), ("'shop'", "user: 0")),
    "C4_tag_only": Mistake(
        SHOP, lambda app: app.update(image="shop:latest"), ("'shop'", "shop:latest")
    ),
    "R1_no_limit": Mistake(SHOP, lambda app: app.pop("memory"), ("shop", "memory")),
    "R1_unit": Mistake(
        SHOP, lambda app: app.update(memory="64 MB"), ("'shop'", "memory: 64 MB")
    ),
    "R1_no_unit": Mistake(
        SHOP, lambda app: app.update(memory=256), ("'shop'", "memory: 256")
    ),
    "R1_no_cpu": Mistake(SHOP, lambda app: app.update(cpus=0), ("'shop'", "cpus: 0")),
    "C4_port": Mistake(SHOP, lambda app: app.update(port=70000), ("port: 70000",)),
    "C4_domain": Mistake(
        SHOP,
        lambda app: app.update(domains=["https://shop.example.com"]),
        ("domains: https://shop.example.com",),
    ),
    "C4_text_for_list": Mistake(
        SHOP, lambda app: app.update(command="node app.js"), ("command: node app.js",)
    ),
    "C4_folder": Mistake(
        SHOP, lambda app: app.update(writable=["/data/../etc"]), ("/data/../etc",)
    ),
    "C4_same_folder": Mistake(
        BLOG, lambda app: app.update(scratch=["/data"]), ("'blog'", "/data, /data")
    ),
    "W1_same_domain": Mistake(
        SHOP,
        lambda app: app.update(domains=["blog.example.com"]),
        ("blog.example.com, blog.example.com",),
    ),
    "C4_no_adaptor": Mistake(
        BLOG,
        lambda app: app["needs"].update(oracle={"memory": "1g"}),
        ("'blog'", "'oracle'", "clickhouse, postgres, redis"),
    ),
    "R1_database_too_small": Mistake(
        BLOG,
        lambda app: app["needs"].update(clickhouse={"memory": "128m"}),
        ("'blog'", "needs.clickhouse.memory: 128m", "512m"),
    ),
    "C4_database_setting": Mistake(
        BLOG,
        lambda app: app["needs"]["redis"].update(image="mine"),
        ("blog.needs.redis.image",),
    ),
    "C4_worker_setting": Mistake(
        BLOG,
        lambda app: app["workers"]["mailer"].update(user=0),
        ("blog.workers.mailer.user",),
    ),
    "R1_worker_without_limit": Mistake(
        BLOG,
        lambda app: app["workers"]["mailer"].pop("memory"),
        ("blog.workers.mailer", "memory"),
    ),
    "C4_worker_named_like_a_version": Mistake(
        BLOG,
        lambda app: app["workers"].update({"web-b": app["workers"]["mailer"]}),
        ("'blog'", "workers: web-b"),
    ),
    "C5_image_and_release": Mistake(
        SHOP,
        lambda app: app.update(release=release()),
        ("mutually exclusive: image|release", "shop"),
    ),
    "C5_neither_image_nor_release": Mistake(
        SHOP, lambda app: app.pop("image"), ("image, release", "shop")
    ),
    "C5_release_setting": Mistake(
        SHOP, lambda app: follow(app, user=0), ("shop.release.user",)
    ),
    "C5_release_with_a_tag": Mistake(
        SHOP,
        lambda app: follow(app, image="ghcr.io/example/shop:latest"),
        ("'shop'", "release.image: ghcr.io/example/shop:latest"),
    ),
    "C5_release_without_a_registry": Mistake(
        SHOP,
        lambda app: follow(app, image="example/shop"),
        ("'shop'", "release.image: example/shop"),
    ),
    "C5_private_half_of_the_key": Mistake(
        SHOP,
        lambda app: follow(app, key=key("PRIVATE")),
        ("release.key of app 'shop'", "cosign.pub", "make a new pair"),
    ),
    "P8_shares": Mistake(
        SHOP,
        lambda app: split(app, {"a": 80, "b": 10}),
        ("'shop'", "ab_test.versions of 80 + 10", "100 together"),
    ),
    "P8_share_of_nobody": Mistake(
        SHOP,
        lambda app: split(app, {"a": 100, "b": 0}),
        ("'shop'", "ab_test.versions.share: 0"),
    ),
    "P8_version_name": Mistake(
        SHOP,
        lambda app: split(app, {"a": 80, "one-page": 20}),
        ("'shop'", "ab_test.versions.name: one-page"),
    ),
    "P8_same_version_twice": Mistake(
        SHOP,
        lambda app: split(app, {"a": 50, "A": 50}, lower=True),
        ("'shop'", "ab_test.versions: a, a"),
    ),
    "P8_release_for_a_fixed_image": Mistake(
        SHOP,
        lambda app: split(app, {"a": 80, "b": 20}, follow="release-b"),
        ("'shop'", "follow: release-b", "fixed image"),
    ),
    "P9_login_without_password": Mistake(
        SHOP,
        lambda app: app.update(login={"user": "owner"}),
        ("'shop'", "login_hash", "shop.sops.yml"),
    ),
    "P9_password_in_the_app_file": Mistake(
        SHOP,
        lambda app: app.update(login={"user": "owner", "password": TOO_SHORT}),
        ("shop.login.password",),
    ),
    "C4_worker_named_like_database": Mistake(
        BLOG,
        lambda app: app["workers"].update(redis=app["workers"]["mailer"]),
        ("'blog'", "redis, redis"),
    ),
    "S2_secret_without_value": Mistake(
        BLOG,
        lambda app: app["secrets"].append("api_key"),
        ("'blog'", "api_key"),
    ),
    "S2_empty_value": Mistake(
        SECRETS, lambda values: values.update(mail_password=""), ("mail_password",)
    ),
    "S2_value_nobody_uses": Mistake(
        SECRETS, lambda values: values.update(old_password="x"), ("old_password",)
    ),
    "S2_weak_password": Mistake(
        SECRETS,
        lambda values: values.update(redis_password=TOO_SHORT),
        ("redis_password", "openssl rand -hex 24"),
    ),
    "N5_no_certificate": Mistake(
        SERVER,
        lambda server: server.update(cloudflare_client_ca="CLOUDFLARE_CLIENT_CA"),
        ("web_mode is cloudflare", "CLOUDFLARE_CLIENT_CA"),
    ),
    "N5_expired_certificate": Mistake(
        SERVER,
        lambda server: server.update(cloudflare_client_ca=expired_certificate()),
        ("cloudflare_client_ca expired",),
    ),
    "D8_unknown_mode": Mistake(
        SERVER, lambda server: server.update(web_mode="open"), ("open", "direct")
    ),
    "S10_not_a_name": Mistake(
        SERVER,
        lambda server: server.update(registry_logins=[login("https://ghcr.io")]),
        ("registry_logins", "'https://ghcr.io'"),
    ),
    "S10_two_logins": Mistake(
        SERVER,
        lambda server: server.update(registry_logins=[login(), login()]),
        ("registry_logins", "ghcr.io, ghcr.io"),
    ),
    "S10_example_left_in": Mistake(
        SERVER,
        lambda server: server.update(registry_logins=[login(token="TOKEN")]),
        ("token for ghcr.io",),
    ),
    "S10_token_that_github_refuses": Mistake(
        SERVER,
        lambda server: server.update(registry_logins=[login(token=WRONG_KIND)]),
        ("token for ghcr.io", "classic"),
    ),
    "B1_no_place_for_backups": Mistake(
        SERVER_SECRETS,
        lambda values: values.pop("backup_storage"),
        ("web1", "backup_storage.url", "docs/setup.md"),
    ),
    "B2_no_password": Mistake(
        SERVER_SECRETS,
        lambda values: values.pop("backup_password"),
        ("backup_password", "openssl rand -hex 24"),
    ),
    "B2_weak_password": Mistake(
        SERVER_SECRETS,
        lambda values: values.update(backup_password=TOO_SHORT),
        ("backup_password", "20 characters"),
    ),
    "B2_storage_without_encryption_on_the_way": Mistake(
        SERVER_SECRETS,
        lambda values: values["backup_storage"].update(url="s3:http://192.0.2.20/web1"),
        ("backup_storage.url", "s3:https://"),
    ),
    "B2_example_left_in": Mistake(
        SERVER_SECRETS,
        lambda values: values["backup_storage"].update(key="KEY"),
        ("no usable backup_storage.key in", "at least 20 characters"),
    ),
    "B2_storage_of_another_server": Mistake(
        "inventory.yml",
        lambda inventory: inventory["servers"]["hosts"].update(web2=twin()),
        ("Two servers have the same backup_storage.url",),
    ),
    "M1_no_email": Mistake(
        MONITORING,
        lambda values: values["monitoring"].pop("email"),
        ("no usable monitoring.email", "docs/setup.md"),
    ),
    "M2_powerful_token_for_the_servers": Mistake(
        MONITORING,
        lambda values: values.update(monitoring_server_token=OWNER_TOKEN),
        ("no usable monitoring_server_token", "does not begin with glsa_"),
    ),
    "M2_wrong_address": Mistake(
        MONITORING,
        lambda values: values["monitoring"]["logs"].update(url="https://example.com"),
        ("no usable monitoring.logs.url", "/loki/api/v1/push"),
    ),
    "M3_unknown_word_for_the_outside_check": Mistake(
        SHOP,
        lambda app: app.update(outside_check="always"),
        ("outside_check", "every_minute"),
    ),
}


@dataclass(frozen=True)
class ConfigRepo:
    """Copies of one working config, each with a mistake of its own."""

    folder: Path

    def _run(self, *command: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PATH": f"{PROJECT / '.tools'}:{os.environ['PATH']}",
            "SOPS_AGE_KEY_FILE": str(self.folder / "age.txt"),
            "ANSIBLE_BECOME_PASSWORD_FILE": str(self.folder / "sudo-password"),
            "ANSIBLE_NOCOLOR": "1",
        }
        return subprocess.run(
            command, cwd=PROJECT, env=env, capture_output=True, text=True
        )

    def copy(self, name: str) -> Path:
        copied = self.folder / name
        shutil.copytree(self.folder / "config", copied)
        return copied

    def change(self, config: Path, file: str, change: Change) -> None:
        path, sops = config / file, ["sops", "--config", str(config / ".sops.yaml")]
        encrypted = file.endswith(".sops.yml")
        if encrypted:
            self._run(*sops, "decrypt", "--in-place", str(path)).check_returncode()
        values = yaml.safe_load(path.read_text())
        change(values)
        path.write_text(yaml.safe_dump(values, sort_keys=False))
        if encrypted:
            self._run(*sops, "encrypt", "--in-place", str(path)).check_returncode()

    def apply(self, config: Path) -> str:
        """Run bin/apply, expect it to stop before connecting, and return what it said."""
        result = self._run("bin/apply", str(config), "--timeout", "1")
        assert result.returncode != 0
        return " ".join((result.stdout + result.stderr).split())

    def try_mistake(self, name: str) -> str:
        config = self.copy(name)
        self.change(config, MISTAKES[name].file, MISTAKES[name].change)
        return self.apply(config)


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> ConfigRepo:
    folder = tmp_path_factory.mktemp("config-repo")
    make_config.build(folder)
    return ConfigRepo(folder)


@pytest.fixture(scope="module")
def answers(repo: ConfigRepo) -> dict[str, str]:
    """Every run spends a few seconds starting Ansible, so do several at once."""
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        return dict(zip(MISTAKES, pool.map(repo.try_mistake, MISTAKES), strict=True))


@pytest.mark.parametrize("name", MISTAKES)
def test_C4_mistake_in_an_app_file_is_refused(
    answers: dict[str, str], name: str
) -> None:
    for text in MISTAKES[name].named:
        assert text in answers[name], f"the message must name {text!r}"
    assert CONNECTED not in answers[name], "it was refused too late"


@pytest.mark.parametrize("name", ["S2_weak_password", "B2_weak_password"])
def test_S2_a_weak_password_is_not_printed(answers: dict[str, str], name: str) -> None:
    assert TOO_SHORT not in answers[name]


def test_S10_a_wrong_token_is_not_printed(answers: dict[str, str]) -> None:
    assert WRONG_KIND not in answers["S10_token_that_github_refuses"]


def test_M2_a_wrong_token_is_not_printed(answers: dict[str, str]) -> None:
    assert OWNER_TOKEN not in answers["M2_powerful_token_for_the_servers"]


def test_M3_a_third_important_website_is_refused(repo: ConfigRepo) -> None:
    config = repo.copy("important-websites")
    for file in (BLOG, SHOP):
        repo.change(config, file, lambda app: app.update(outside_check="every_minute"))
    third = yaml.safe_load((config / SHOP).read_text())
    third["domains"] = ["third.example.com"]
    (config / "apps/web1/third.yml").write_text(yaml.safe_dump(third))
    answer = repo.apply(config)
    assert "web1/blog.yml, web1/shop.yml, web1/third.yml" in answer
    assert "at most 2 on all servers together" in answer
    assert CONNECTED not in answer


def test_C5_a_private_key_is_not_printed(answers: dict[str, str]) -> None:
    assert KEY_TEXT not in answers["C5_private_half_of_the_key"]


def test_P9_a_hash_that_the_web_server_does_not_know_is_refused(
    repo: ConfigRepo,
) -> None:
    """Such as the kind that "openssl passwd" makes. Otherwise nobody could log in."""
    config = repo.copy("unusable-hash")
    repo.change(config, BLOG, lambda app: app.update(login={"user": "owner"}))
    wrong = "$6$" + TOO_SHORT
    repo.change(config, SECRETS, lambda values: values.update(login_hash=wrong))
    answer = repo.apply(config)
    assert "login_hash of app 'blog' is not a bcrypt hash" in answer
    assert "caddy hash-password" in answer
    assert TOO_SHORT not in answer and CONNECTED not in answer


def everything_new(app: Settings) -> None:
    follow(app)
    split(app, {"a": 80, "b": 20}, follow="release-b")


@pytest.mark.parametrize("change", [lambda app: None, everything_new])
def test_C4_the_config_without_a_mistake_is_accepted(
    repo: ConfigRepo, change: Change
) -> None:
    """Otherwise every test above could pass for the wrong reason."""
    config = repo.copy(f"correct-{change.__name__.strip('<>')}")
    repo.change(config, SHOP, change)
    assert CONNECTED in repo.apply(config)


def test_C4_a_file_with_another_ending_is_refused(repo: ConfigRepo) -> None:
    config = repo.copy("ending")
    (config / SHOP).rename(config / "apps/web1/shop.yaml")
    answer = repo.apply(config)
    assert "shop.yaml" in answer
    assert CONNECTED not in answer


def test_S1_values_that_are_not_encrypted_are_refused(repo: ConfigRepo) -> None:
    config = repo.copy("not-encrypted")
    (config / SECRETS).write_text("mail_password: visible-to-everyone\n")
    answer = repo.apply(config)
    assert "blog.sops.yml is not encrypted" in answer
    assert "visible-to-everyone" not in answer
