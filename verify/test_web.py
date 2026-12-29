"""The websites, as visitors see them (PRD section 6, Web)."""

from typing import Any
from urllib.request import Request, urlopen

import pytest
from app_files import App
from conftest import Outside, Server

DEFAULT_HEADERS = {
    "strict-transport-security",
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
}
# Prints a domain and how much of its certificate's life is left, in percent. It asks the
# web server itself, because in Cloudflare mode visitors only see Cloudflare's certificate.
# There it shows its certificate and then refuses us. openssl calls that an error only when
# the refusal arrives before it stops by itself, so its exit code says nothing.
CERTIFICATE_LIFE = r"""
pem=$(openssl s_client -connect 127.0.0.1:443 -servername {domain} </dev/null 2>/dev/null || true)
start=$(date +%s -d "$(openssl x509 -noout -startdate <<<"$pem" | cut -d= -f2)")
end=$(date +%s -d "$(openssl x509 -noout -enddate <<<"$pem" | cut -d= -f2)")
echo {domain} $(( 100 * (end - $(date +%s)) / (end - start) ))
"""
MONTH = 30 * 24 * 3600

type Visits = dict[str, dict[str, dict[str, Any]]]


@pytest.fixture(scope="module")
def domains(apps: list[App]) -> list[str]:
    found = [domain for app in apps for domain in app.domains]
    if not found:
        pytest.skip("the config has no apps yet")
    return found


@pytest.fixture(scope="module")
def visits(outside: Outside, domains: list[str], apps: list[App]) -> Visits:
    """The page of each website that answers 200 when the app is well, over HTTPS and HTTP."""
    return outside.visit(
        domain + app.settings["health"] for app in apps for domain in app.domains
    )


@pytest.fixture
def behind_cloudflare(settings: dict[str, Any]) -> None:
    if settings["web_mode"] == "direct":
        pytest.skip("this server uses the direct mode")


@pytest.fixture(scope="module")
def private(apps: list[App]) -> set[str]:
    """Pages of apps that want a login first."""
    return {d + a.settings["health"] for a in apps if a.has_login for d in a.domains}


def test_W1_every_website_has_trusted_https(visits: Visits, private: set[str]) -> None:
    broken = {
        page: seen["https"]["error"] or seen["https"]["status"]
        for page, seen in visits.items()
        if seen["https"]["status"] != 200 and page not in private
    }
    assert broken == {}


def test_P9_private_copies_let_no_stranger_in(
    visits: Visits, private: set[str]
) -> None:
    if not private:
        pytest.skip("no app has a login")
    seen = {page: visits[page]["https"] for page in private}
    open_to_all = {page: s for page, s in seen.items() if s["status"] != 401}
    assert not open_to_all, "expected status 401 without a password"


def test_W1_http_leads_to_https(visits: Visits) -> None:
    for page, seen in visits.items():
        answer = seen["http"]
        assert answer["status"] in (301, 308), f"{page}: {answer}"
        assert answer["headers"]["location"] == f"https://{page}"


def test_W1_certificates_renew_in_time(server: Server, domains: list[str]) -> None:
    """Caddy renews when a third of the lifetime is left, so a quarter means it cannot."""
    asked = "".join(CERTIFICATE_LIFE.format(domain=domain) for domain in domains)
    shown = server.as_operator(f"bash -eu <<'ASK'\n{asked}\nASK")
    left = {line.split()[0]: int(line.split()[1]) for line in shown.splitlines()}
    assert left.keys() == set(domains), "NOT TESTED: a certificate is missing"
    too_old = {domain: percent for domain, percent in left.items() if percent <= 25}
    assert too_old == {}, "percent of its life that is left"


def test_W2_safe_headers_are_there(visits: Visits) -> None:
    for page, seen in visits.items():
        missing = DEFAULT_HEADERS - seen["https"]["headers"].keys()
        assert not missing, f"{page} does not send {missing}"


@pytest.mark.usefixtures("behind_cloudflare")
def test_N5_web_server_wants_the_certificate_of_our_own_zone(
    server: Server, domains: list[str]
) -> None:
    """Every Cloudflare customer can send traffic from Cloudflare's addresses.

    The second way names another site first, and asks for ours once it is connected. The
    third puts a space behind the name, which Caddy ignores only when it picks the site.
    """
    visits = [
        f"curl -skS -m 10 -o /dev/null -w 'let us in: {domain} as {name}\\n'"
        f" --resolve {name}:443:127.0.0.1 -H 'Host: {domain}' https://{name}/ 2>&1 || true"
        for domain in domains
        for name in (domain, "vps-verify.invalid")
    ]
    visits += [
        f"printf 'GET / HTTP/1.1\\r\\nHost: {domain}\\r\\nConnection: close\\r\\n\\r\\n' |"
        f" timeout 10 openssl s_client -quiet -connect 127.0.0.1:443 -servername '{domain} '"
        " 2>&1 | grep -m1 -E 'alert|HTTP/' | sed 's/^/openssl: /'"
        for domain in domains
    ]
    answers = [a for a in server.as_operator("\n".join(visits)).splitlines() if a]
    from_tools = [a for a in answers if a.startswith(("curl:", "openssl:"))]
    refused = [a for a in from_tools if "alert" in a]
    assert len(refused) == len(visits), answers


@pytest.mark.usefixtures("behind_cloudflare")
def test_N5_certificate_of_our_zone_is_valid_for_another_month(
    server: Server, settings: dict[str, Any], domains: list[str]
) -> None:
    check = f"openssl x509 -noout -enddate -checkend {MONTH}"
    shown = server.as_operator(
        f"{check} <<'PEM' || true\n{settings['cloudflare_client_ca']}\nPEM"
    )
    assert "will not expire" in shown, f"make a new one, see docs/setup.md: {shown}"


@pytest.mark.usefixtures("behind_cloudflare")
def test_N5_addresses_of_cloudflare_are_current(
    server: Server, settings: dict[str, Any]
) -> None:
    expected = settings.get("cloudflare_addresses") or cloudflare_now()
    rules = server.as_root("iptables -S DOCKER-USER; ip6tables -S DOCKER-USER")
    let_in = {
        line.split(" -s ")[1].split()[0]
        for line in rules.splitlines()
        if "--ctorigdstport 443" in line and " -s " in line
    }
    assert let_in == set(expected), "run bin/apply to take over the new list"


def cloudflare_now() -> list[str]:
    found: list[str] = []
    for kind in ("ips-v4", "ips-v6"):
        # Cloudflare refuses the name that Python gives itself.
        request = Request(
            f"https://www.cloudflare.com/{kind}", headers={"User-Agent": "curl/8"}
        )
        with urlopen(request, timeout=20) as answer:
            found += answer.read().decode().split()
    return found
