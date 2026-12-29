"""Drives the two machines from tests/vm/start: web1 (the server) and outside."""

import os
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

import yaml

PROJECT = Path(__file__).resolve().parents[2]
BENCH = PROJECT / ".test-vm"
CONFIG = BENCH / "config"
INSTALL_LOG = BENCH / "install.log"
PUBLIC = "192.0.2.10"
PUBLIC_IPV6 = "2001:db8::10"
TUNNEL = "10.90.0.1"
VISITOR = "192.0.2.20"
# Otherwise a visitor is 127.0.0.1, because our Cloudflare runs on the same machine. In a
# log, that looks the same as a web server that wrote down its own address by mistake.
AS_VISITOR = ("--interface", VISITOR)

type Result = subprocess.CompletedProcess[str]


def environment() -> dict[str, str]:
    """What the operator would type in: the sudo password, and where the age key is."""
    return {
        **os.environ,
        "SOPS_AGE_KEY_FILE": str(BENCH / "age.txt"),
        "ANSIBLE_BECOME_PASSWORD_FILE": str(BENCH / "sudo-password"),
        # A restored machine does not know the connections opened before.
        "ANSIBLE_SSH_CONTROL_PATH_DIR": f"/tmp/vps-builder-{time.monotonic_ns()}",
        "ANSIBLE_NOCOLOR": "1",
        "PYTHONWARNINGS": "ignore",
    }


def run(*command: str, stdin: str | None = None) -> Result:
    return subprocess.run(
        command,
        cwd=PROJECT,
        env=environment(),
        input=stdin,
        capture_output=True,
        text=True,
    )


def apply(*options: str, config: Path = CONFIG) -> Result:
    """Run bin/apply. Example: apply("--tags", "access").returncode == 0"""
    return run("bin/apply", str(config), *options)


def verify(*options: str, config: Path = CONFIG) -> Result:
    """Run bin/verify, scanning from outside. Example: verify("-k", "A2")"""
    scan = f"ssh -F {BENCH / 'ssh_config'} outside"
    return run("bin/verify", str(config), "--scan-through", scan, *options)


def ssh(address: str, script: str, login: str = "ubuntu", key: str = "key") -> Result:
    """Log in with one key only. Example: ssh(TUNNEL, "id", "alice", "alice-phone")"""
    config = (BENCH / "ssh_config").read_text().splitlines()
    one_key = BENCH / f"ssh_config-{key}"
    jump_keys = [line for line in config if "IdentityFile" not in line]
    jump_keys.insert(1, f"    IdentityFile {BENCH / 'key'}")
    one_key.write_text("\n".join(jump_keys) + f"\n    IdentityFile {BENCH / key}\n")
    options = ["-F", str(one_key), "-l", login, "-o", "ConnectTimeout=5"]
    return run("ssh", *options, address, script)


def outside(script: str) -> Result:
    return run("ssh", "-F", str(BENCH / "ssh_config"), "outside", script)


def storage(script: str) -> str:
    """Run a script next to the stand-in for Backblaze. It knows both keys and $BUCKET.

    Example: storage('curl --user "$OWNER_KEY_ID:$OWNER_KEY" "$BUCKET/config"')
    """
    signed = 'curl() { command curl --aws-sigv4 aws:amz:us-east-1:s3 "$@"; }'
    whole = f"set -a; source /etc/internet/storage.env; {signed}\n{script}"
    result = outside(f"sudo bash -c {shlex.quote(whole)}")
    result.check_returncode()
    return result.stdout


def as_root(script: str) -> str:
    """Run a script on web1 as alice with sudo, through the tunnel."""
    password = (BENCH / "sudo-password").read_text()
    options = ["-F", str(BENCH / "ssh_config"), "-l", "alice", TUNNEL]
    # Read the whole script first: "docker exec" would take the rest of it as its input.
    shell = """bash -c 'script=$(cat); exec bash -c "$script" </dev/null'"""
    command = ["ssh", *options, f"sudo -S -p '' {shell}"]
    result = run(*command, stdin=f"{password}\n{script}\n")
    if result.returncode != 0:
        raise RuntimeError(f"{script!r} failed: {result.stdout}{result.stderr}")
    return result.stdout


def containers_not_ready() -> list[str]:
    """Those that stopped, and databases that do not answer yet, with their state."""
    states = as_root("docker ps --all --format '{{.Names}}: {{.Status}}'").splitlines()
    waiting = ("(health: starting)", "(unhealthy)")
    return [s for s in states if ": Up " not in s or s.endswith(waiting)]


def port_answers(port: int, address: str = PUBLIC) -> bool:
    """Whether the outside world can connect to a TCP port of web1."""
    probe = f"timeout 3 bash -c '</dev/tcp/{address}/{port}'"
    return outside(probe).returncode == 0


def fetch(url: str, *options: str) -> Result:
    """curl on the machine outside. Example: fetch("https://blog.example.com/", "-i")"""
    trusted = "--cacert /etc/internet/ca.crt"
    return outside(
        f"curl -sS --max-time 40 {trusted} {shlex.join(options)} {shlex.quote(url)}"
    )


def snapshot(action: str, name: str, *machines: str) -> None:
    """Of both machines, unless you name some. Example: snapshot("load", "fresh")"""
    run("tests/vm/snapshot", action, name, *machines).check_returncode()


def config_with(folder: Path, file: str, change: Any) -> Path:
    """Copy the config repo, let change() edit one of its files, and return the copy."""
    run("cp", "-r", f"{CONFIG}/.", str(folder)).check_returncode()
    values = yaml.safe_load((folder / file).read_text())
    change(values)
    (folder / file).write_text(yaml.safe_dump(values, sort_keys=False))
    return folder


SERVER_SECRETS = "host_vars/web1/secrets.sops.yml"
BLOG_SECRETS = "apps/web1/blog.sops.yml"


def set_secret(
    config: Path, name: str, value: Any, where: str = SERVER_SECRETS
) -> None:
    """Set a value in an encrypted file. Example: set_secret(copy, "registry_logins", [])"""
    # "sops set" takes no lists.
    run(*sops(config), "decrypt", "--in-place", str(config / where)).check_returncode()
    values = yaml.safe_load((config / where).read_text())
    write_secrets(config, where, {**values, name: value})


def write_secrets(config: Path, where: str, values: dict[str, Any]) -> None:
    """Make or replace an encrypted file of a config repo."""
    (config / where).write_text(yaml.safe_dump(values, sort_keys=False))
    run(*sops(config), "encrypt", "--in-place", str(config / where)).check_returncode()


def sops(config: Path) -> tuple[str, ...]:
    return (".tools/sops", "--config", str(config / ".sops.yaml"))
