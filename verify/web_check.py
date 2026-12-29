"""Visits websites like a browser would, from wherever it runs, and prints what came back.

Uses only the standard library, so it can be sent to another machine:
    ssh somewhere python3 - blog.example.com/healthz < verify/web_check.py
"""

import http.client
import json
import sys
from dataclasses import asdict, dataclass, field

PATIENCE = 20


@dataclass(frozen=True)
class Answer:
    """What came back. An error means that nothing did."""

    status: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    error: str = ""


def visit(connection: http.client.HTTPConnection, path: str) -> Answer:
    """Example: visit(HTTPSConnection("blog.example.com"), "/").status == 200"""
    try:
        connection.request("GET", path)
        answer = connection.getresponse()
    except (OSError, http.client.HTTPException) as error:
        return Answer(error=repr(error))
    finally:
        connection.close()
    headers = {name.lower(): value for name, value in answer.getheaders()}
    return Answer(answer.status, headers)


def visit_both_ways(page: str) -> dict[str, Answer]:
    domain, slash, path = page.partition("/")
    return {
        "https": visit(
            http.client.HTTPSConnection(domain, timeout=PATIENCE), slash + path
        ),
        "http": visit(
            http.client.HTTPConnection(domain, timeout=PATIENCE), slash + path
        ),
    }


if __name__ == "__main__":
    seen = {page: visit_both_ways(page) for page in sys.argv[1:]}
    print(json.dumps(seen, default=asdict))
