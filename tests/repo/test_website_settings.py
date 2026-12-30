"""N5, S4: what the web server is told to trust."""

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
from conftest import PROJECT

CADDYFILE = PROJECT / "roles/web/templates/Caddyfile.j2"
FIRST = "-----BEGIN CERTIFICATE-----\nMIIBfirst+/\nAAAA==\n-----END CERTIFICATE-----\n"
SECOND = FIRST.replace("first", "second")


def settings_that_trust(certificates: str) -> str:
    """The Caddyfile of a server without apps, behind Cloudflare."""
    choices = {
        "ansible_managed": "Ansible managed",
        "web_mode": "cloudflare",
        "web_client_ca": certificates,
        "web_allowed": ["192.0.2.0/24"],
        "web_acme_directory": "",
        "web_acme_root": "",
        "web_apps": [],
    }
    as_ansible_does = "#jinja2: trim_blocks: True\n"
    text = trust_as_template(as_ansible_does + CADDYFILE.read_text())
    return Templar(DataLoader(), variables=choices).template(text)


def trusted(certificates: str) -> list[str]:
    lines = settings_that_trust(certificates).splitlines()
    return [line.split()[1] for line in lines if line.split()[:1] == ["trust_der"]]


def test_S4_a_new_certificate_changes_the_settings_themselves() -> None:
    """Found on 2026-12-29: Caddy only looks at a file again if its settings changed."""
    assert trusted(FIRST) == ["MIIBfirst+/AAAA=="]
    assert trusted(SECOND) == ["MIIBsecond+/AAAA=="]


def test_S4_the_old_and_the_new_certificate_can_be_trusted_together() -> None:
    assert trusted(FIRST + SECOND) == ["MIIBfirst+/AAAA==", "MIIBsecond+/AAAA=="]
