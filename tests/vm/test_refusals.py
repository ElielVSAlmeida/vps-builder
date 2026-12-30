"""bin/apply stops before changing a server when something is wrong.

Needs the test machines: tests/vm/start
"""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import bench
import make_config
import pytest


@pytest.fixture(scope="module", autouse=True)
def nothing_was_changed(shared_fresh_server: None) -> Iterator[None]:
    yield
    left_behind = "getent group vps-admins || ls /etc/wireguard/wg0.conf"
    assert bench.ssh(bench.PUBLIC, left_behind).returncode != 0


@pytest.fixture
def pretend(request: pytest.FixtureRequest) -> Iterator[None]:
    """Cover one file on web1 with other contents, then uncover it."""
    file, contents = request.param
    cover = f"cat > /tmp/cover && sudo mount --bind /tmp/cover {file}"
    options = ["-F", str(bench.BENCH / "ssh_config"), "-l", "ubuntu", bench.PUBLIC]
    bench.run("ssh", *options, cover, stdin=contents).check_returncode()
    yield
    bench.ssh(bench.PUBLIC, f"sudo umount {file}").check_returncode()


def refused(config: Path = bench.CONFIG, *options: str) -> str:
    """Run bin/apply, expect it to stop, and return what it said."""
    # Nothing answers in the tunnel of a fresh server, so do not wait long for it.
    result = bench.apply("--timeout", "3", *options, config=config)
    assert result.returncode != 0
    return result.stdout


OTHER_UBUNTU = (
    'NAME="Ubuntu"\nID=ubuntu\nVERSION_ID="24.04"\nVERSION="24.04 LTS (Noble)"\n'
)


@pytest.mark.parametrize(
    "pretend", [("/usr/lib/os-release", OTHER_UBUNTU)], indirect=True
)
@pytest.mark.usefixtures("pretend")
def test_D2_other_ubuntu_version_is_refused() -> None:
    message = refused()
    assert "24.04" in message, "the message must name what was found"
    assert "26.04" in message, "the message must name what is supported"


# Never run against this computer to prove this: web1 claims to be this computer.
THIS_COMPUTER = Path("/etc/machine-id").read_text()


@pytest.mark.parametrize("pretend", [("/etc/machine-id", THIS_COMPUTER)], indirect=True)
@pytest.mark.usefixtures("pretend")
def test_A7_own_computer_is_refused() -> None:
    assert "web1 is the computer you are running this on" in refused()


def local_connection(inventory: dict[str, Any]) -> None:
    inventory["servers"]["hosts"]["web1"]["ansible_connection"] = "local"


def no_time_zone(server: dict[str, Any]) -> None:
    del server["time_zone"]


def misspelled_time_zone(server: dict[str, Any]) -> None:
    server["time_zone"] = "Europe/Lisbonn"


def shared_tunnel_address(everyone: dict[str, Any]) -> None:
    everyone["people"][1]["devices"][0]["wireguard_address"] = "10.90.0.2"


def shared_wireguard_key(everyone: dict[str, Any]) -> None:
    alice, bob = everyone["people"]
    bob["devices"][0]["wireguard_public_key"] = alice["devices"][0][
        "wireguard_public_key"
    ]


def shared_ssh_key(everyone: dict[str, Any]) -> None:
    """The comment at the end of a key is not part of it, so it must not hide this."""
    alice, bob = everyone["people"]
    key = " ".join(alice["devices"][0]["ssh_key"].split()[:2])
    bob["devices"][0]["ssh_key"] = f"{key} another-comment"


def example_key_left_in(everyone: dict[str, Any]) -> None:
    everyone["people"][0]["devices"][0]["ssh_key"] = "SSH_PUBLIC_KEY"


def person_without_password(everyone: dict[str, Any]) -> None:
    everyone["people"][1]["name"] = "carol"


def person_named_like_provider_account(inventory: dict[str, Any]) -> None:
    inventory["servers"]["hosts"]["web1"]["provider_user"] = "alice"


def too_little_memory_for_both(shop: dict[str, Any]) -> None:
    """web1 has 3 GB. shop alone would fit, but not next to blog and its databases."""
    shop["memory"] = "1500m"


INVENTORY = "inventory.yml"
EVERYONE = "group_vars/all.yml"
SERVER = "host_vars/web1/main.yml"
SHOP = "apps/web1/shop.yml"


@pytest.mark.parametrize(
    ("file", "mistake", "message"),
    [
        pytest.param(INVENTORY, local_connection, "ansible_connection", id="A7_local"),
        pytest.param(SERVER, no_time_zone, "time_zone", id="H2_no_time_zone"),
        pytest.param(
            SERVER, misspelled_time_zone, "Europe/Lisbonn", id="H2_misspelled"
        ),
        pytest.param(
            EVERYONE, shared_tunnel_address, "10.90.0.2", id="A3_same_address"
        ),
        pytest.param(
            EVERYONE, shared_wireguard_key, "wireguard_public_key", id="A3_same_key"
        ),
        pytest.param(EVERYONE, shared_ssh_key, "same ssh_key", id="A3_same_ssh_key"),
        pytest.param(EVERYONE, example_key_left_in, "SSH_PUBLIC_KEY", id="A3_example"),
        pytest.param(EVERYONE, person_without_password, "carol", id="A5_no_password"),
        pytest.param(
            INVENTORY,
            person_named_like_provider_account,
            "alice",
            id="A5_provider_name",
        ),
        pytest.param(
            SHOP,
            too_little_memory_for_both,
            "The memory limits of all apps, databases and workers add up to",
            id="R2_memory",
        ),
    ],
)
def test_mistake_in_the_config_is_refused(
    tmp_path: Path, file: str, mistake: Callable[[dict[str, Any]], None], message: str
) -> None:
    config = bench.config_with(tmp_path, file, mistake)
    assert message in refused(config), "the message must name the wrong value"


@pytest.mark.parametrize("name", ["root", "backup"])
def test_A3_person_named_like_a_system_account_is_refused(
    tmp_path: Path, name: str
) -> None:
    def rename_bob(everyone: dict[str, Any]) -> None:
        everyone["people"][1]["name"] = name

    config = bench.config_with(tmp_path, EVERYONE, rename_bob)
    real_hash = make_config.password_hash("test")
    hashes = {"people_password_hashes": {"alice": real_hash, name: real_hash}}
    message = refused(config, "-e", json.dumps(hashes))
    assert f"'{name}' is an account that belongs to the system" in message


@pytest.mark.parametrize(
    "value", ["PASSWORD_HASH", "the-password-itself", "$6$cut$off"]
)
def test_A5_something_else_than_a_password_hash_is_refused(value: str) -> None:
    hashes = {"alice": value, "bob": make_config.password_hash("test")}
    message = refused(
        bench.CONFIG, "-e", json.dumps({"people_password_hashes": hashes})
    )
    assert "The password hash of 'alice' is not one" in message
    assert value not in message, "it may be the password itself, so never print it"
