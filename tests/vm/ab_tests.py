"""An A/B test for blog, and a private copy of it to try things on (P8, P9)."""

import secrets
from pathlib import Path
from typing import Any

import bench
import sample_apps
import yaml

BLOG = "apps/web1/blog.yml"
STAGING = "apps/web1/blog-staging.yml"
STAGING_SECRETS = "apps/web1/blog-staging.sops.yml"
PASSWORD = secrets.token_hex(12)
LOGIN = ("--user", f"owner:{PASSWORD}")

type Settings = dict[str, Any]


def versions(share_of_b: int) -> list[Settings]:
    """The second one runs its own release, and knows a setting that the first does not."""
    return [
        {"name": "a", "share": 100 - share_of_b},
        {
            "name": "b",
            "share": share_of_b,
            "follow": "release-b",
            "environment": {"COLOR": "red"},
        },
    ]


def staging_copy(release: Settings) -> Settings:
    """Both versions run the same release, and visitors choose with a link.

    One is called "new", a name that the web server's settings once used themselves.
    """
    app = sample_apps.smallest_app("staging.example.com")
    app.pop("image")
    chosen = [{"name": name, "share": 50, "follow": "staging"} for name in ("a", "new")]
    return {
        **app,
        "release": {**release, "app": "blog", "follow": "staging"},
        "ab_test": {"name": "checkout", "versions": chosen},
        "login": {"user": "owner"},
    }


def password_hash() -> str:
    """The way that the message of bin/apply says."""
    ask = f"echo {PASSWORD} | docker exec -i web-caddy-1 caddy hash-password"
    return bench.as_root(ask).strip()


def split_blog(following: Path, folder: Path) -> Path:
    """The config repo of a server that follows releases, with both added."""
    bench.run("cp", "-r", f"{following}/.", str(folder)).check_returncode()
    blog = yaml.safe_load((folder / BLOG).read_text())
    blog["ab_test"] = {"name": "checkout", "versions": versions(20)}
    (folder / BLOG).write_text(yaml.safe_dump(blog, sort_keys=False))
    copy = staging_copy(blog["release"])
    (folder / STAGING).write_text(yaml.safe_dump(copy, sort_keys=False))
    bench.write_secrets(folder, STAGING_SECRETS, {"login_hash": password_hash()})
    return folder
