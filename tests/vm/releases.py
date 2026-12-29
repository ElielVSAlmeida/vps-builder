"""Publishes signed releases of blog on web1, the way its GitHub workflow does."""

import json
import time
from pathlib import Path
from typing import Any

import private_registry
import sample_apps

import bench

FOLDER = "/opt/releases"
IMAGE = "localhost:5000/blog"
# Runs, but never answers: Python loads this file before the program of the app file.
NEVER_ANSWERS = (
    "RUN echo 'import time; time.sleep(3600)' > "
    "$(python3 -c 'import site; print(site.getsitepackages()[0])')/sitecustomize.py"
)

type Settings = dict[str, Any]


def make_keys() -> str:
    """One for blog and one of a stranger. Returns the public half of blog's."""
    return bench.as_root(f"""set -e; umask 077; mkdir -p {FOLDER} && cd {FOLDER}
        for owner in blog stranger; do
            openssl ecparam -name prime256v1 -genkey -noout -out $owner.pem 2>/dev/null
        done
        openssl ec -in blog.pem -pubout 2>/dev/null""")


def replace_key() -> str:
    """The old one stays, as the signer "old". Returns the public half of the new one."""
    return bench.as_root(f"""set -e; umask 077; cd {FOLDER}
        for half in pem key pub; do mv blog.$half old.$half; done
        openssl ecparam -name prime256v1 -genkey -noout -out blog.pem 2>/dev/null
        openssl ec -in blog.pem -pubout 2>/dev/null""")


def follow_releases(folder: Path) -> Path:
    """A config repo in which blog follows releases from a private registry."""
    login, key = private_registry.start(), make_keys()

    def follow(app: Settings) -> None:
        app.pop("image")
        app["release"] = {"image": IMAGE, "key": key}

    config = bench.config_with(folder, "apps/web1/blog.yml", follow)
    bench.set_secret(config, "registry_logins", [login])
    return config


def build(commit: str, extra: str = "") -> str:
    """Upload an image, and return its digest. The server has to download it again."""
    lines = f"FROM {sample_apps.IMAGE}\\nLABEL commit={commit}\\n"
    dockerfile = f"{FOLDER}/{commit}.Dockerfile"
    shown = bench.as_root(f"""set -e; cd {FOLDER}
        printf '{lines}' > {dockerfile}; cat >> {dockerfile} <<'EXTRA'
{extra}
EXTRA
        docker build --quiet --tag {IMAGE}:{commit} - < {dockerfile} >/dev/null 2>&1
        docker push --quiet {IMAGE}:{commit} >/dev/null
        docker inspect --format '{{{{index .RepoDigests 0}}}}' {IMAGE}:{commit}""")
    return shown.strip().split("@")[1]


def sign(digest: str, number: int, signer: str = "blog", **notes: str) -> None:
    """Without any online service. Notes replace what the signature says."""
    said = {"app": "blog", "tag": "release", "commit": f"commit{number}", **notes}
    options = " ".join(f"-a {name}={value}" for name, value in said.items())
    bench.as_root(f"""set -e; cd {FOLDER}; export COSIGN_PASSWORD= HOME=/root
        [ -e none.json ] || cosign signing-config create --out none.json 2>/dev/null
        [ -e {signer}.key ] || cosign import-key-pair --yes --key {signer}.pem \\
            --output-key-prefix {signer} >/dev/null 2>&1
        cosign sign --yes --key {signer}.key --signing-config none.json \\
            -a number={number} {options} {IMAGE}@{digest} >sign.log 2>&1 || {{
                cat sign.log >&2; exit 1; }}""")


def move_tag(commit: str, tag: str = "release") -> None:
    """The last step of the workflow. From now on the server sees it."""
    bench.as_root(f"""set -e
        docker tag {IMAGE}:{commit} {IMAGE}:{tag}
        docker push --quiet {IMAGE}:{tag} >/dev/null
        docker image rm {IMAGE}:{commit} {IMAGE}:{tag} >/dev/null""")


def publish(number: int, extra: str = "", tag: str = "release") -> str:
    """Everything the workflow does. Example: publish(2) releases "commit2"."""
    digest = build(f"commit{number}", extra)
    sign(digest, number, tag=tag)
    move_tag(f"commit{number}", tag)
    return digest


def running(service: str = "web", app: str = "blog") -> str:
    """The digest that a container has now."""
    shown = f"docker inspect --format '{{{{.Config.Image}}}}' app-{app}-{service}-1"
    return bench.as_root(f"{shown} || true").strip().rpartition("@")[2]


def remembered(tag: str = "release", app: str = "blog") -> Settings:
    """What the server says about a release. Example: remembered()["commit"]"""
    lines = [json.loads(line) for line in bench.as_root("vps-deploy list").splitlines()]
    found = [line for line in lines if (line["app"], line["tag"]) == (app, tag)]
    assert len(found) == 1, f"expected {app} and {tag} once in {lines}"
    return found[0]


def wait_until_running(digest: str, seconds: int, service: str = "web") -> float:
    """Returns how long it took."""
    began = time.monotonic()
    while running(service) != digest:
        if time.monotonic() - began > seconds:
            log = bench.as_root("journalctl -u vps-deploy -n 20 --no-pager -o cat")
            raise AssertionError(f"{digest} did not run within {seconds}s: {log}")
        time.sleep(1)
    return time.monotonic() - began


def look_now() -> None:
    """What the timer does every minute. The service fails when a release is refused.

    Returns when it is done and has written down how it went.
    """
    # A start while it is busy only joins that look, which may have asked the registry before
    # the tag moved. A deploy of blog is busy for 5 seconds after its container is there.
    # Without the reset, systemd silently skips the sixth start within 10 seconds.
    bench.as_root(
        """state() { systemctl show --property ActiveState --value vps-deploy.service; }
        while [ "$(state)" = activating ]; do sleep 0.2; done
        systemctl reset-failed vps-deploy.service
        systemctl start vps-deploy.service || true"""
    )
