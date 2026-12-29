"""S10: private images. The server can download them, and nobody else learns the token."""

from typing import Any

import app_files
import pytest
from conftest import Server
from registry_rights import needless_rights

FILE = "/root/.docker/config.json"
GITHUB = "ghcr.io"

# Reads the token on the server itself, because the server's log keeps every command.
ASK_GITHUB = f"""python3 - <<'PYTHON'
import base64, json, urllib.request
login = json.load(open("{FILE}"))["auths"]["{GITHUB}"]["auth"]
token = base64.b64decode(login).decode().split(":", 1)[1]
headers = {{"Authorization": "Bearer " + token}}
request = urllib.request.Request("https://api.github.com/user", headers=headers)
print(urllib.request.urlopen(request, timeout=20).headers.get("X-OAuth-Scopes", ""))
PYTHON"""


@pytest.fixture(scope="module")
def registries(settings: dict[str, Any]) -> list[str]:
    return [login["registry"] for login in settings["registry_logins"]]


def test_S10_only_root_can_read_the_logins(server: Server) -> None:
    assert server.as_root(f"stat -c '%a %U:%G' {FILE}") == "600 root:root"
    assert server.as_root("stat -c '%a %U:%G' /root/.docker") == "700 root:root"


def test_S10_private_images_can_still_be_downloaded(
    server: Server, registries: list[str], apps: list[app_files.App]
) -> None:
    """A token that expired shows only at the next change, or on a new server.

    Apps that follow releases are asked for every minute: see test_deploys.py.
    """
    images = {app.settings["image"] for app in apps if "image" in app.settings}
    for image in sorted(images):
        if image.split("/")[0] in registries:
            # It is there already, so this only asks the registry.
            server.as_root(f"docker pull --quiet {image}")


def test_S10_github_token_can_only_read_images(
    server: Server, registries: list[str]
) -> None:
    if GITHUB not in registries:
        return
    needless = needless_rights(server.as_root(ASK_GITHUB))
    assert needless == set(), f"replace the token by one without {sorted(needless)}"
