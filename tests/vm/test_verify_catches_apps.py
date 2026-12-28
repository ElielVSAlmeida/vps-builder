"""H6: bin/verify fails when Docker, an app or a website is unsafe. Each test breaks one thing.

Needs the test machines: tests/vm/start
"""

from pathlib import Path

import bench
import make_certificates
import probe
import pytest

pytestmark = pytest.mark.usefixtures("installed_server")

DAEMON = "/etc/docker/daemon.json"
CADDYFILE = "/srv/caddy/config/Caddyfile"
RELOAD = (
    "docker exec web-caddy-1 caddy reload --config=/etc/caddy/Caddyfile"
    " --address=unix//config/admin.sock"
)
SLEEP = f"{probe.IMAGE} sleep 600"
# Breaks only what its options say, so the other checks have nothing to report.
SAFE = f"docker run --detach --name app-shop-extra-1 {probe.LIMITS} --cpus 1"
PG_HBA = "/var/lib/postgresql/18/docker/pg_hba.conf"

BROKEN = {
    "C1_users_not_separated": (
        f"sed -i /userns-remap/d {DAEMON} && systemctl restart docker",
        "test_C1_users_in_containers_are_separated",
    ),
    "C2_docker_socket": (
        f"{SAFE} --volume /var/run/docker.sock:/s {SLEEP}",
        "test_C2_no_container_sees_the_docker_socket_or_the_server",
    ),
    "C2_docker_group": (
        "usermod --append --groups docker bob",
        "test_C2_docker_only_listens_on_this_server",
    ),
    "C3_extra_rights": (
        f"{SAFE} --cap-add NET_ADMIN {SLEEP}",
        "test_C3_containers_have_no_extra_rights",
    ),
    "C4_app_is_down": (
        "docker stop app-shop-web-1",
        "test_C4_exactly_the_containers_in_the_config_run",
    ),
    "C4_extra_container": (
        f"{SAFE} {SLEEP}",
        "test_C4_exactly_the_containers_in_the_config_run",
    ),
    "C4_app_is_not_ready": (
        "docker pause app-shop-web-1",
        "test_C4_every_app_says_it_is_ready",
    ),
    "D7_public_port": (
        f"{SAFE} --publish 127.0.0.1:9000:80 {SLEEP}",
        "test_D7_only_the_web_server_has_public_ports",
    ),
    "H2_next_major_version": (
        "sed -i s/5:29/5:30/ /etc/apt/preferences.d/docker",
        "test_H2_docker_updates_itself_within_its_major_version",
    ),
    "N3_ports_for_everyone": (
        f"sed -i s/127.0.0.1/0.0.0.0/ {DAEMON} && systemctl restart docker",
        "test_N3_ports_are_private_unless_an_app_says_otherwise",
    ),
    "N4_no_container_firewall": (
        "iptables -F DOCKER-USER && ip6tables -F DOCKER-USER",
        "test_N4_other_public_container_ports_are_blocked",
    ),
    "N4_only_ipv6_is_open": (
        "ip6tables -F DOCKER-USER",
        "test_N4_other_public_container_ports_are_blocked",
    ),
    "N4_rule_lost_at_boot": (
        "iptables -A DOCKER-USER -j RETURN",
        "test_N4_firewall_files_match_the_rules_in_use",
    ),
    "N5_web_for_everyone": (
        "iptables -I DOCKER-USER -p tcp -m conntrack --ctorigdstport 443 -j RETURN",
        "test_A1_N1_N5_ipv4_scan_from_outside",
    ),
    "N5_any_cloudflare_customer": (
        f"sed -i s/require_and_verify/request/ {CADDYFILE} && {RELOAD}",
        "test_N5_web_server_wants_the_certificate_of_our_own_zone",
    ),
    "N5_old_address_list": (
        "iptables -D DOCKER-USER -s 192.0.2.21 -p tcp"
        " -m conntrack --ctorigdstport 443 -j RETURN",
        "test_N5_addresses_of_cloudflare_are_current",
    ),
    "N6_database_on_the_internet": (
        "docker network connect app-blog_edge app-blog-redis-1",
        "test_N6_databases_have_no_way_out",
    ),
    "N6_apps_can_reach_each_other": (
        "iptables -I FORWARD -j ACCEPT",
        "test_N6_containers_of_one_app_are_out_of_reach_of_others",
    ),
    "N6_any_password": (
        f"docker exec app-blog-postgres-1 sh -c 'echo host all all all trust > {PG_HBA}'"
        " && docker exec app-blog-postgres-1 psql -U app -c 'SELECT pg_reload_conf()'",
        "test_N6_databases_want_the_right_password",
    ),
    "N8_tunnel_is_open": (
        "iptables -D DOCKER-USER -i br-+ -d 10.0.0.0/8 -j DROP",
        "test_N7_N8_containers_cannot_reach_private_addresses",
    ),
    "R1_no_limits": (
        f"docker run --detach --name app-shop-extra-1 {SLEEP}",
        "test_R1_every_container_has_limits",
    ),
    "R1_endless_log": (
        f"sed -i /log-opts/d {DAEMON} && systemctl restart docker",
        "test_R1_logs_of_containers_have_a_size_cap",
    ),
    "R3_no_swap": ("swapoff /swapfile", "test_R3_there_is_a_small_swap_file"),
    "R4_no_clean_up": (
        "systemctl stop docker-cleanup.timer",
        "test_R4_unused_images_are_removed_at_night",
    ),
    "S2_secret_in_a_variable": (
        f'{SAFE} --env KEY="$(cat /srv/apps/blog/secrets/mail_password)" {SLEEP}',
        "test_S2_no_secret_is_in_settings_or_logs",
    ),
    "S2_folder_open_to_others": (
        "chmod 0755 /srv/apps",
        "test_S2_secrets_are_closed_to_other_users",
    ),
    "W1_no_website": (
        "docker stop web-caddy-1",
        "test_W1_every_website_has_trusted_https",
    ),
    "W2_no_safe_headers": (
        f"sed -i '/import safe_headers/d' {CADDYFILE} && {RELOAD}",
        "test_W2_safe_headers_are_there",
    ),
}


@pytest.mark.parametrize("name", BROKEN)
def test_H6_unsafe_platform_is_reported(name: str) -> None:
    sabotage, check = BROKEN[name]
    bench.as_root(sabotage)
    result = bench.verify("-k", check, "--tb=line")
    assert result.returncode == 1, f"verify passed, or could not run: {result.stdout}"
    assert f"{check}[ansible://web1]" in result.stdout.split("FAILED")[-1]
    assert "NOT TESTED" not in result.stdout, "it failed for another reason"


def test_H6_certificate_that_expires_soon_is_reported(tmp_path: Path) -> None:
    """In time to replace it: after that, every website is down (N5)."""
    soon = make_certificates.authority("soon", days=20).pem
    config = bench.config_with(
        tmp_path,
        "host_vars/web1/main.yml",
        lambda settings: settings.update(cloudflare_client_ca=soon),
    )
    result = bench.verify("-k", "certificate_of_our_zone", config=config)
    assert result.returncode == 1, result.stdout
    assert "make a new one, see docs/setup.md" in result.stdout
