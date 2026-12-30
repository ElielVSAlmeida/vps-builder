"""S4: replaces every secret as docs/setup.md says. The new one works, and the old one does not.

Tried elsewhere: the passwords of databases (test_apps.py), the sudo password
(test_access_changes.py), and the key of the config repo (tests/repo/test_config_repo_key.py).

Needs the test machines: tests/vm/start
"""

import secrets
import time
from pathlib import Path
from typing import Any

import bench
import make_certificates
import make_config
import monitoring_settings
import private_registry
import pytest
import releases
import watched
import yaml
from test_collector import new_mark, say
from test_rebuild import MAKE_BUCKET, NEW_BUCKET, STORAGE
from test_restore import copy_now, read, write
from test_storage import status as storage_status
from test_websites import AS_CLOUDFLARE, NO_ANSWER, TO_BLOG

EVERYONE = "group_vars/all.yml"
SERVER = "host_vars/web1/main.yml"
MONITORING = "group_vars/all.sops.yml"
ONLY_ACCESS = ("--tags", "access")

NEW_STORAGE_KEY = """
curl -sS --fail-with-body --user "$OWNER_KEY_ID:$OWNER_KEY" "$BUCKET?policy" |
    sed 's#"server-web1"#"server-web1", "server-new"#g' > /tmp/policy
versitygw admin --access "$OWNER_KEY_ID" --secret "$OWNER_KEY" \
    --endpoint-url http://127.0.0.1:7071 \
    create-user --access server-new --secret {key} --role user
curl -sS --fail-with-body --user "$OWNER_KEY_ID:$OWNER_KEY" \
    -X PUT "$BUCKET?policy" --data @/tmp/policy
"""
DELETE_OLD_STORAGE_KEY = """
versitygw admin --access "$OWNER_KEY_ID" --secret "$OWNER_KEY" \
    --endpoint-url http://127.0.0.1:7071 delete-user --access "$SERVER_KEY_ID"
"""
# networkd does not give a tunnel that exists already another key.
CHANGE_TUNNEL = """sudo python3 - <<'EDIT'
import pathlib, yaml
file = pathlib.Path("/etc/netplan/50-cloud-init.yaml")
values = yaml.safe_load(file.read_text())
tunnel = values["network"]["tunnels"]["wg0"]
{change}
file.write_text(yaml.safe_dump(values))
EDIT
sudo ip link delete wg0; sudo netplan apply"""


def copy_of(config: Path, folder: Path) -> Path:
    bench.run("cp", "-r", f"{config}/.", str(folder)).check_returncode()
    return folder


def edit(config: Path, file: str, change: dict[str, Any]) -> None:
    values = yaml.safe_load((config / file).read_text())
    (config / file).write_text(yaml.safe_dump({**values, **change}, sort_keys=False))


def new_grafana_token() -> str:
    """Grafana Cloud takes only this one from now on."""
    token = f"glc_{secrets.token_hex(20)}"
    numbers = monitoring_settings.login("1", token)
    lines = monitoring_settings.login("2", token)
    bench.outside(f"""sudo sed -i -e 's#^NUMBERS_LOGIN=.*#NUMBERS_LOGIN={numbers}#' \
        -e 's#^LINES_LOGIN=.*#LINES_LOGIN={lines}#' /etc/internet/grafana.env
        sudo systemctl restart internet""").check_returncode()
    return token


USE_NEW_CERTIFICATE = """cd /etc/internet && sudo cp new-zone.crt zone.crt &&
sudo cp new-zone.key zone.key && sudo systemctl restart internet"""


def new_cloudflare_certificate() -> str:
    """Cloudflare has it next to the old one. Returns what the server has to trust."""
    authority = make_certificates.authority("second authority")
    zone = authority.sign("zone")
    zone.save(bench.BENCH, "new-zone")
    for half in ("crt", "key"):
        text = (bench.BENCH / f"new-zone.{half}").read_text()
        bench.outside(
            f"sudo tee /etc/internet/new-zone.{half} >/dev/null <<'PEM'\n{text}PEM"
        ).check_returncode()
    return authority.pem


def as_cloudflare(certificate: str) -> str:
    files = (
        f"--cert /etc/internet/{certificate}.crt --key /etc/internet/{certificate}.key"
    )
    return bench.outside(f"{AS_CLOUDFLARE} {files} {TO_BLOG}").stdout


def test_S4_tokens_and_keys_of_other_companies(
    following_server: Path, tmp_path: Path
) -> None:
    """One run for all of them, because each run takes minutes."""
    config = copy_of(following_server, tmp_path)
    login = private_registry.replace_token()
    storage_key, grafana_token = secrets.token_hex(20), new_grafana_token()
    bench.storage(NEW_STORAGE_KEY.format(key=storage_key))
    place = {"url": f"s3:https://{STORAGE}/web1", "key_id": "server-new"}
    bench.set_secret(config, "registry_logins", [login])
    bench.set_secret(config, "backup_storage", {**place, "key": storage_key})
    bench.set_secret(config, "monitoring_server_token", grafana_token, MONITORING)
    edit(config, SERVER, {"cloudflare_client_ca": new_cloudflare_certificate()})
    release = {"image": releases.IMAGE, "key": releases.replace_key()}
    edit(config, "apps/web1/blog.yml", {"release": release})

    result = bench.apply("--tags", "apps", "--diff", config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    for secret in (login["token"], storage_key, grafana_token):
        assert secret not in result.stdout

    assert (as_cloudflare("new-zone"), as_cloudflare("zone")) == ("200", NO_ANSWER)
    # The guide's last step at Cloudflare. All visits below come through it.
    bench.outside(USE_NEW_CERTIFICATE).check_returncode()

    bench.storage(DELETE_OLD_STORAGE_KEY)
    assert storage_status("note", "--upload-file /etc/hostname") == "403"
    copy_now()

    good = releases.publish(2)
    releases.wait_until_running(good, seconds=95)
    releases.sign(releases.build("late"), 3, signer="old")
    releases.move_tag("late")
    releases.look_now()
    assert releases.running() == good, "a release with the old key runs"
    said = releases.remembered()["problem"] or "nothing"
    assert "is refused" in said, f"about the old key, the server said: {said}"

    mark = new_mark()
    say(mark)
    asked = f'{{app="blog"}} |= "{mark}"'
    watched.wait_for(lambda: watched.count_lines(asked), "line with the new token")


@pytest.mark.usefixtures("installed_server")
def test_S4_password_of_the_backups(tmp_path: Path) -> None:
    """It comes with a new bucket. The old copies stay as they are."""
    config = copy_of(bench.CONFIG, tmp_path)
    bench.storage(MAKE_BUCKET)
    known = yaml.safe_load(
        bench.run(
            *bench.sops(config), "decrypt", str(config / bench.SERVER_SECRETS)
        ).stdout
    )
    place = {**known["backup_storage"], "url": f"s3:https://{STORAGE}/{NEW_BUCKET}"}
    bench.set_secret(config, "backup_storage", place)
    bench.set_secret(config, "backup_password", secrets.token_hex(24))
    result = bench.apply("--tags", "apps", config=config)
    assert result.returncode == 0, result.stdout[-3000:]

    write("precious")
    copy_now()
    write("mistake")
    restored = bench.run("bin/restore", str(config), "web1", "blog", "--yes")
    assert restored.returncode == 0, restored.stdout[-3000:]
    assert read() == ["precious"] * 4
    checks = bench.verify("-k", "test_backup or test_archive", config=config)
    assert checks.returncode == 0, checks.stdout[-3000:]
    opened = f"""export AWS_ACCESS_KEY_ID={place["key_id"]} AWS_SECRET_ACCESS_KEY={place["key"]}
        export RESTIC_PASSWORD={known["backup_password"]}
        restic --no-cache --cacert /etc/vps-backup/authority.pem -r {place["url"]} \
            cat config 2>&1 || true"""
    assert "wrong password" in bench.as_root(opened)


def wait_for_login(key: str = "alice-laptop") -> None:
    deadline = time.monotonic() + 60
    while bench.ssh(bench.TUNNEL, "true", "alice", key).returncode != 0:
        assert time.monotonic() < deadline, "no login through the changed tunnel"
        time.sleep(2)


@pytest.mark.usefixtures("installed_server")
def test_S4_wireguard_key_of_the_server(tmp_path: Path) -> None:
    config = copy_of(bench.CONFIG, tmp_path)
    key = make_config.new_wireguard_key()
    bench.set_secret(config, "wireguard_private_key", key.private)
    stopped = bench.apply(*ONLY_ACCESS, config=config)
    assert stopped.returncode != 0
    assert "Could not log in as alice" in " ".join(stopped.stdout.split())

    change = f'tunnel["peers"][0]["keys"]["public"] = "{key.public}"'
    bench.outside(CHANGE_TUNNEL.format(change=change)).check_returncode()
    wait_for_login()
    result = bench.apply(*ONLY_ACCESS, config=config)
    assert result.returncode == 0, result.stdout[-3000:]
    wait_for_login()
    assert not bench.port_answers(22), "public SSH stayed open"


def use_key(config: Path, name: str) -> None:
    """Let bin/apply log in with this key only."""
    text = (bench.BENCH / "ssh_config").read_text()
    changed = bench.BENCH / f"ssh_config-with-{name}"
    changed.write_text(text.replace("alice-laptop", name))
    inventory = yaml.safe_load((config / "inventory.yml").read_text())
    server = inventory["servers"]["hosts"]["web1"]
    server["ansible_ssh_common_args"] = f"-F {changed}"
    (config / "inventory.yml").write_text(yaml.safe_dump(inventory))


@pytest.mark.usefixtures("installed_server")
def test_S4_ssh_and_wireguard_key_of_a_laptop(tmp_path: Path) -> None:
    config = copy_of(bench.CONFIG, tmp_path)
    for half in ("alice-new", "alice-new.pub"):
        (bench.BENCH / half).unlink(missing_ok=True)
    everyone = yaml.safe_load((config / EVERYONE).read_text())
    new = make_config.device(bench.BENCH, "alice", "new", 5)
    devices = everyone["people"][0]["devices"]
    edit(config, EVERYONE, with_devices(everyone, [*devices, new]))
    first = bench.apply(*ONLY_ACCESS, config=config)
    assert first.returncode == 0, first.stdout[-3000:]

    private = (bench.BENCH / "alice-new.wireguard").read_text()
    change = f'tunnel.update(key="{private}", addresses=["10.90.0.5/24"])'
    bench.outside(CHANGE_TUNNEL.format(change=change)).check_returncode()
    wait_for_login("alice-new")
    use_key(config, "alice-new")
    others = [device for device in devices if device["name"] != "laptop"]
    edit(config, EVERYONE, with_devices(everyone, [*others, new]))
    second = bench.apply(*ONLY_ACCESS, config=config)
    assert second.returncode == 0, second.stdout[-3000:]
    wait_for_login("alice-new")
    old = bench.ssh(bench.TUNNEL, "true", "alice", "alice-laptop")
    assert old.returncode != 0, "the old SSH key still works"


def with_devices(everyone: dict[str, Any], devices: list[Any]) -> dict[str, Any]:
    alice, *others = everyone["people"]
    return {"people": [{**alice, "devices": devices}, *others]}
