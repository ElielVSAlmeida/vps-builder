"""Makes a config repo like examples/config, with keys that exist only for one test run (S9).

Example: uv run --locked python tests/vm/make_config.py .test-vm
"""

import base64
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import make_certificates
import monitoring_settings
import sample_apps
import yaml
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

PROJECT = Path(__file__).resolve().parents[2]
SERVER_TUNNEL_ADDRESS = "10.90.0.1"
STORAGE_BUCKET = "https://192.0.2.20:7070/web1"
DEVICES = {"alice": {"laptop": 2, "phone": 3}, "bob": {"laptop": 4}}

type Settings = dict[str, Any]


@dataclass(frozen=True)
class WireguardKey:
    private: str
    public: str


def new_wireguard_key() -> WireguardKey:
    """Same format as `wg genkey` and `wg pubkey`, which this computer may not have."""
    key = X25519PrivateKey.generate()
    halves = key.private_bytes_raw(), key.public_key().public_bytes_raw()
    return WireguardKey(*(base64.b64encode(half).decode() for half in halves))


def run(*command: str, stdin: str | None = None, **env: str) -> str:
    tools = f"{PROJECT / '.tools'}:{os.environ['PATH']}"
    result = subprocess.run(
        command,
        input=stdin,
        env={**os.environ, "PATH": tools, **env},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{command[0]} failed: {result.stderr}")
    return result.stdout.strip()


def new_ssh_key(file: Path) -> str:
    """Create a key pair and return the public half without its comment."""
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(file))
    return file.with_suffix(".pub").read_text().strip()


def device(bench: Path, person: str, name: str, number: int) -> Settings:
    key = new_wireguard_key()
    (bench / f"{person}-{name}.wireguard").write_text(key.private)
    return {
        "name": name,
        "ssh_key": new_ssh_key(bench / f"{person}-{name}"),
        "wireguard_public_key": key.public,
        "wireguard_address": f"10.90.0.{number}",
    }


def people(bench: Path) -> list[Settings]:
    return [
        {
            "name": person,
            "devices": [device(bench, person, name, n) for name, n in names.items()],
        }
        for person, names in DEVICES.items()
    ]


def password_hash(password: str) -> str:
    return run("openssl", "passwd", "-6", "-stdin", stdin=password)


def web_settings(authority: str) -> Settings:
    """Cloudflare mode, with the machine "outside" as Cloudflare and Let's Encrypt."""
    return {
        "web_mode": "cloudflare",
        "cloudflare_client_ca": authority,
        "cloudflare_addresses": ["192.0.2.21/32", "2001:db8::21/128"],
        "web_acme_directory": "https://192.0.2.20:8443/acme/local/directory",
        "web_acme_root": authority,
    }


def backup_settings() -> Settings:
    """The limited key of the stand-in for Backblaze, which can hide files but not delete."""
    return {
        "backup_storage": {
            "url": f"s3:{STORAGE_BUCKET}",
            "key_id": "server-web1",
            "key": secrets.token_hex(20),
        },
        "backup_password": secrets.token_hex(24),
    }


def settings(
    bench: Path, server_key: WireguardKey, password: str, authority: str
) -> dict[str, Settings]:
    """Every file of the config repo, before encryption."""
    server = {
        "public_ipv4": "192.0.2.10",
        "public_ipv6": "2001:db8::10",
        "provider_user": "ubuntu",
        "ansible_ssh_common_args": f"-F {bench / 'ssh_config'}",
    }
    return {
        "inventory.yml": {"servers": {"hosts": {"web1": server}}},
        "group_vars/all.yml": {
            "people": people(bench),
            "monitoring_ca": authority,
        },
        "group_vars/all.sops.yml": monitoring_settings.fresh(),
        "host_vars/web1/main.yml": {
            "time_zone": "America/Sao_Paulo",
            "wireguard_address": SERVER_TUNNEL_ADDRESS,
            **web_settings(authority),
            "backup_storage_ca": authority,
        },
        "host_vars/web1/secrets.sops.yml": {
            "wireguard_private_key": server_key.private,
            "people_password_hashes": {
                name: password_hash(password) for name in DEVICES
            },
            **backup_settings(),
        },
        **sample_apps.files("web1"),
    }


def outside_network(bench: Path, server_key: WireguardKey) -> Settings:
    """Network settings of the machine that plays alice's laptop: its tunnel starts at boot."""
    peer = {
        "keys": {"public": server_key.public},
        "endpoint": "192.0.2.10:51820",
        "allowed-ips": [f"{SERVER_TUNNEL_ADDRESS}/32"],
    }
    return {
        "mode": "wireguard",
        "addresses": ["10.90.0.2/24"],
        "key": (bench / "alice-laptop.wireguard").read_text(),
        "peers": [peer],
    }


def save_storage_keys(bench: Path, server: Settings) -> None:
    """For the stand-in for Backblaze: the owner's key, and the limited one of the server."""
    owner = {"ROOT_ACCESS_KEY": "owner", "ROOT_SECRET_KEY": secrets.token_hex(20)}
    values = {
        **owner,  # the names that the storage program reads
        "OWNER_KEY_ID": owner["ROOT_ACCESS_KEY"],
        "OWNER_KEY": owner["ROOT_SECRET_KEY"],
        "SERVER_KEY_ID": server["key_id"],
        "SERVER_KEY": server["key"],
        "BUCKET": STORAGE_BUCKET,
    }
    lines = [f"{name}={value}\n" for name, value in values.items()]
    (bench / "storage.env").write_text("".join(lines))


def build(bench: Path) -> None:
    """Write bench/config, encrypted like a real one, and the keys to use it."""
    age_key = bench / "age.txt"
    run("age-keygen", "-o", str(age_key))
    age_public = run("age-keygen", "-y", str(age_key))
    password = secrets.token_hex(16)
    (bench / "sudo-password").write_text(password)
    server_key = new_wireguard_key()
    authority = make_certificates.authority("test authority")
    authority.save(bench, "ca")
    authority.sign("zone").save(bench, "zone")

    config = bench / "config"
    files = settings(bench, server_key, password, authority.pem)
    server_secrets = files["host_vars/web1/secrets.sops.yml"]
    save_storage_keys(bench, server_secrets["backup_storage"])
    monitoring_settings.save_keys(bench, files["group_vars/all.sops.yml"])
    for name, values in files.items():
        (config / name).parent.mkdir(parents=True, exist_ok=True)
        (config / name).write_text(yaml.safe_dump(values, sort_keys=False))
    rule = {"path_regex": r"\.sops\.yml$", "age": age_public}
    rules_file = config / ".sops.yaml"
    rules_file.write_text(yaml.safe_dump({"creation_rules": [rule]}))
    encrypt = ["sops", "--config", str(rules_file), "encrypt", "--in-place"]
    for secret_file in config.rglob("*.sops.yml"):
        run(*encrypt, str(secret_file))

    tunnel = {"wg0": outside_network(bench, server_key)}
    (bench / "outside-tunnel.yml").write_text(yaml.safe_dump({"tunnels": tunnel}))


if __name__ == "__main__":
    os.umask(0o077)
    build(Path(sys.argv[1]).resolve())
