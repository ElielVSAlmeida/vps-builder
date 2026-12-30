"""Asks every app for its health, the way a visitor would (M1)."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from vps_deploy.web import NoAnswer, Web

from vps_metrics.docker import Container
from vps_metrics.numbers import Number


@dataclass(frozen=True)
class Website:
    """One container that visitors reach. An A/B test has more than one."""

    app: str
    container: str
    port: int
    health: str
    domain: str


def is_healthy(site: Website, containers: list[Container], web: Web) -> bool:
    """Many frameworks refuse a strange name or plain HTTP, so it looks like a visit."""
    wanted = (site.app, site.container)
    found = [c for c in containers if (c.app, c.service) == wanted and c.is_running]
    if not found or not found[0].address:
        return False
    headers = {"Host": site.domain, "X-Forwarded-Proto": "https"}
    address = f"http://{found[0].address}:{site.port}{site.health}"
    try:
        return web.ask("GET", address, headers).status == 200
    except NoAnswer:
        return False


def health_numbers(
    sites: list[Website], containers: list[Container], web: Web
) -> list[Number]:
    """All at the same time, so one that hangs does not hold up the others."""
    if not sites:
        return []
    with ThreadPoolExecutor(max_workers=len(sites)) as pool:
        answers = list(pool.map(lambda site: is_healthy(site, containers, web), sites))
    return [
        Number("vps_app_healthy", {"app": site.app, "container": site.container}, ok)
        for site, ok in zip(sites, answers, strict=True)
    ]
