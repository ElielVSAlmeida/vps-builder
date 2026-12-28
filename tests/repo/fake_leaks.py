"""Made-up values that look like leaks, assembled only while a test runs.

They are never written out whole here, because this file goes through the
same commit check it helps to test (S9).
"""

import base64
import random
import string
import subprocess
from pathlib import Path

ALPHANUMERIC = string.ascii_letters + string.digits
SEED = 20261228


def random_text(length: int, alphabet: str = ALPHANUMERIC) -> str:
    """Return the same made-up text on every run, e.g. random_text(36)."""
    return "".join(random.Random(SEED).choices(alphabet, k=length))


def github_token() -> str:
    return "ghp_" + random_text(36)


def wireguard_config() -> str:
    key = base64.b64encode(random.Random(SEED).randbytes(32)).decode()
    return f"[Interface]\nPrivateKey = {key}"


def wireguard_yaml() -> str:
    key = base64.b64encode(random.Random(SEED).randbytes(32)).decode()
    return f'wireguard_peer_psk: "{key}"'


def ssh_private_key(folder: Path) -> str:
    """Generate a throwaway SSH key in folder and return its private half."""
    key_file = folder / "throwaway"
    command = ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f"]
    subprocess.run([*command, str(key_file)], check=True)
    return key_file.read_text()


def public_ipv4() -> str:
    return ".".join(["51", "68", "20", "7"])


def provider_ipv4() -> str:
    """In the range that some providers give to servers instead of a public address."""
    return ".".join(["100", "64", "7", "9"])


def public_ipv6() -> str:
    return ":".join(["2a01", "4f8", "c17", "b0f", "", "2"])


def personal_email() -> str:
    return "@".join(["jane.doe", "gmail.com"])


def sops_value() -> str:
    return "db_password: ENC" + "[AES256_GCM,data:" + random_text(12) + ",type:str]"


def ansible_vault() -> str:
    return "$ANSIBLE" + "_VAULT;1.1;AES256\n" + random_text(80, string.hexdigits)


def age_file() -> str:
    return "-----BEGIN AGE " + "ENCRYPTED FILE-----\n" + random_text(64)


def password_hash() -> str:
    return "$y$" + "j9T$" + random_text(22) + "$" + random_text(43)
