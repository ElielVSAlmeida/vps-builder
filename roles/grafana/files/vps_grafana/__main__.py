"""The role runs this on the operator's computer. The settings come in as JSON.

Example: echo "$settings" | python3 roles/grafana/files/vps_grafana update ../my-servers
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from vps_grafana.everything import Owner  # noqa: E402
from vps_grafana.settings import Settings  # noqa: E402
from vps_grafana.web import GrafanaError  # noqa: E402


def main(command: str, config: str) -> int:
    """Prints what it changed, or with "look" what it would change."""
    owner = Owner.of(Settings.of(json.load(sys.stdin), Path(config)))
    try:
        names = owner.update() if command == "update" else owner.differences()
    except GrafanaError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(names))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
