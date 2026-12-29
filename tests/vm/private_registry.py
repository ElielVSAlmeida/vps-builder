"""A registry on web1 that, like GitHub's, gives nothing to anyone without a login."""

from secrets import token_hex

import bench

FOLDER = "/opt/registry"
IMAGE = (
    "docker.io/library/registry:3"
    "@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)

# Not in a container, because verify reports every container that no app file asks for.
UNIT = f"""[Unit]
Description=Plays GitHub's registry
[Service]
Environment=REGISTRY_AUTH=htpasswd REGISTRY_AUTH_HTPASSWD_REALM=test
Environment=REGISTRY_AUTH_HTPASSWD_PATH={FOLDER}/htpasswd
Environment=REGISTRY_HTTP_ADDR=127.0.0.1:5000
# Its own settings open this one to everyone, which verify reports (H3).
Environment=REGISTRY_HTTP_DEBUG_ADDR=127.0.0.1:5001
ExecStart={FOLDER}/registry serve {FOLDER}/config.yml
[Install]
WantedBy=multi-user.target
"""


def replace_token() -> dict[str, str]:
    """From now on only the new one gets in. The registry notices a changed file itself."""
    login = {"registry": "localhost:5000", "user": "reader", "token": token_hex(20)}
    make_hash = "caddy hash-password --algorithm bcrypt --bcrypt-cost 5 --plaintext"
    bench.as_root(
        f"""set -e
        umask 022; mkdir -p {FOLDER}
        echo "reader:$(docker exec web-caddy-1 {make_hash} {login["token"]})" > {FOLDER}/htpasswd"""
    )
    return login


def start() -> dict[str, str]:
    """Returns the login, as it belongs in registry_logins."""
    login = replace_token()
    bench.as_root(
        f"""set -e
        docker create --name registry {IMAGE}
        docker cp registry:/bin/registry {FOLDER}/registry
        docker cp registry:/etc/distribution/config.yml {FOLDER}/config.yml
        docker rm registry; docker image rm {IMAGE}
        cat > /etc/systemd/system/registry.service <<'UNIT'
{UNIT}UNIT
        systemctl daemon-reload; systemctl enable --now registry
        curl -s --retry 20 --retry-connrefused --retry-delay 1 -o /dev/null localhost:5000/v2/"""
    )
    return login
