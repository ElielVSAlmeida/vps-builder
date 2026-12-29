"""A registry on web1 that, like GitHub's, gives nothing to anyone without a login."""

from secrets import token_hex

import bench

FOLDER = "/opt/registry"
IMAGE = (
    "docker.io/library/registry:3"
    "@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)


def start() -> dict[str, str]:
    """Returns the login, as it belongs in registry_logins."""
    login = {"registry": "localhost:5000", "user": "reader", "token": token_hex(20)}
    make_hash = "caddy hash-password --algorithm bcrypt --bcrypt-cost 5 --plaintext"
    bench.as_root(f"""set -e
        umask 022; mkdir -p {FOLDER}
        echo "reader:$(docker exec web-caddy-1 {make_hash} {login["token"]})" > {FOLDER}/htpasswd
        docker run --detach --name registry --restart unless-stopped \\
            --publish 127.0.0.1:5000:5000 --volume {FOLDER}:/auth:ro \\
            --env REGISTRY_AUTH=htpasswd --env REGISTRY_AUTH_HTPASSWD_REALM=test \\
            --env REGISTRY_AUTH_HTPASSWD_PATH=/auth/htpasswd {IMAGE}
        sleep 3""")
    return login
