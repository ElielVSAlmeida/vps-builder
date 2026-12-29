# Monitoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner gets an email when an app, a backup, a deploy or a login is not as it should be, and finds the reason in one place.

**Architecture:** A small Python service, `vps-metrics`, writes the numbers about containers, backups and deploys to a file. Grafana Alloy sends that file, the server's own numbers and all logs to Grafana Cloud. It has no root rights and no access to Docker. Alerts, dashboards and website checks are files in this repo, which `bin/apply` sends to Grafana from the operator's computer. Once an hour the backup program saves the same logs and numbers in the owner's storage.

**Tech Stack:** Grafana Alloy 1.23.0, Python 3.14 from Ubuntu (standard library only), systemd, Caddy 2.11.9, restic 0.18.1. In the tests: Grafana 13.4.1, Prometheus 3.17.0, Loki 3.7.11, Mailpit 1.35.1.

**Spec:** [2026-12-29-monitoring-design.md](../specs/2026-12-29-monitoring-design.md)

## Global Constraints

- Only throwaway VMs. Never `localhost`, a real server or a real Grafana account.
- Examples and tests use `192.0.2.0/24`, `2001:db8::/32` and `example.com`; keys are generated during the test (S9).
- The collector gets no root, no capability, no Docker group and no secret besides its own token (C2). At most 256 MB of memory (M7).
- The tokens for Grafana's settings and checks never reach a server.
- If monitoring is missing, broken or slow, the apps keep running and `bin/apply` still installs them (M6).
- Visitor addresses are complete on the server and in Grafana, and shortened in the archive (M9).
- 14 days in Grafana, 13 months in the archive. At most 100,000 website checks in a month of 31 days.
- Full module names, role-prefixed variables, `argument_specs.yml`, `no_log` on secrets. A second run reports `changed=0`. `--check` works on a fresh server.
- Python: typed, functions under 20 lines, everything outside the program behind a small class that tests can replace.
- Commit messages are under 4 words and unsigned.

## What was built differently

- **Alerts and dashboards** are in `roles/grafana/files`, both as YAML, because the role is the only one that uses them. `monitoring/` does not exist.
- **The web server's numbers** have the label `container` instead of `version`. The A/B version is part of the container's name.
- **The long-term copy** is a program of its own, `vps_archive`, with the role `archive`. It shares only the storage with `vps_backup`. It collects every 5 minutes without a key or internet, and uploads once an hour.
- **A restore never picks an archive,** because archives have another tag and the backup program looks only for its own.
- **After the review of 2026-12-29:** an app with an endless answer no longer hides the numbers of the others. The long-term copy watches both of its steps, and a day stays on the server until all of it was collected. There is an alert for logs that do not arrive. Monitoring is installed after everything else, and `--tags access` tells the collector about new devices.
- **The load test** uses the test app `blog`, which is the same kind of program as the example app, and a server with 3 GB. It stops when 5% take longer than half a second.

## Names used everywhere

**In `my-servers`,** for all servers together. Without `monitoring`, nothing of this is installed, and `bin/verify` says so:

```yaml
monitoring:
  metrics: {url: https://prometheus-example.grafana.net/api/prom/push, user: "1"}
  logs: {url: https://logs-example.grafana.net/loki/api/v1/push, user: "2"}
  grafana_url: https://example.grafana.net
  checks_url: https://synthetic-monitoring-api-example.grafana.net
  email: owner@example.com
# Encrypted:
monitoring_server_token: ...     # the only one that a server gets
monitoring_grafana_token: ...
monitoring_checks_token: ...
monitoring_heartbeat_url: ...    # the address of the check at Healthchecks.io
```

**In an app file:** `outside_check: every_minute`, for at most two websites of all servers together.

**On the server:** `/usr/local/sbin/vps-metrics` with the commands `run` (the service) and `print`. It writes `/run/vps-metrics/server.prom` and `/run/vps-metrics/containers.json`, every 15 seconds, each in one step.

| Number | Labels |
|---|---|
| `vps_container_running`, `vps_container_restarts_total`, `vps_container_cpu_seconds_total`, `vps_container_cpu_limit`, `vps_container_memory_bytes`, `vps_container_memory_limit_bytes`, `vps_container_out_of_memory_total` | `app`, `container` |
| `vps_app_healthy` | `app`, `container` |
| `vps_backup_last_copy_seconds` | `app`, `part` |
| `vps_backup_rehearsal_ok` | `app` |
| `vps_deploy_failed` | `app`, `release` |
| `vps_expires_seconds` | `what`: a domain, `registry token` or `cloudflare certificate` |
| `vps_archive_last_success_seconds` | `step`: `collect` or `upload` |
| `vps_metrics_written_seconds` | none, so that an old file is noticed |
| `web_requests_total`, `web_request_seconds` | `app`, `container`, `status` (such as `5xx`) |

The last row is counted by the collector from Caddy's access log, because only that log knows the A/B version. Every number and line also has `server`. Logs have `server`, `app` and `container`, or `server` and `unit`. Lines about a login that no device of the config made also get `event="strange_login"`.

**In this repo:** `monitoring/alerts/{apps,server,logins}.yml` and `monitoring/dashboards/{apps,app,server}.json`. An alert is `name`, `source` (`metrics` or `logs`), `query`, `for` and `says`; the role turns it into Grafana's form.

Role order: `logs`, …, `web`, `old_apps`, `backup`, **`metrics`**, **`collector`**, and **`grafana`** last, which only talks to Grafana from the operator's computer.

## Review Focus

1. Docker is restarting, or a container disappears while it is being read: the other numbers are still written. (Task 1)
2. An app prints a line that is no JSON, 1 MB long or not UTF-8: it still arrives, and the next ones too. (Task 3)
3. Grafana is away for hours: disk use stays below its limit, and `bin/apply` finishes with a warning. (Tasks 3 and 4)
4. The clock of a month with 31 days, and a site added on another server: the checks still fit the free plan. (Task 5)
5. An app puts someone's address, a password or Grafana's label syntax in a log line: nothing gets a label it chose itself. (Tasks 2 and 3)

---

### Task 1: The numbers of a server (M1, M2, R6)

**Files:** create `roles/server_programs/files/vps_metrics/{__init__,__main__,docker,cgroup,health,books,files}.py`, `roles/metrics/`, `tests/repo/test_metrics.py`, `tests/repo/fake_server.py`; modify `roles/server_programs/vars/main.yml`, `playbooks/site.yml`, `roles/server_check/tasks/main.yml`.

**Interfaces — produces:** `books.numbers(settings, now) -> list[Number]` for backups, deploys and expiry dates; `docker.Docker.containers() -> list[Container]`; `Number(name, labels, value)`; `files.as_text(numbers) -> str` in Prometheus' text format.

- [ ] Tests first: the text format with quotes, backslashes and line breaks in a label; a container that disappears between the list and the details; memory without the file cache; a deploy that was given up; a copy that never happened is `0`; an app that answers 500, answers slowly or not at all; one source that raises does not stop the others.
- [ ] The service runs as root but without internet: `IPAddressDeny=any`, `IPAddressAllow=172.16.0.0/12`, `ProtectSystem=strict`, `MemoryMax=64M`. It needs the containers' addresses only to ask their health.
- [ ] R6: a warning from `bin/apply` and `bin/verify`, never a refusal: `web1 has 4 apps on 4 processors. More than 3 can slow each other down.`

### Task 2: Requests that can be followed (M4)

**Files:** modify `roles/web/templates/Caddyfile.j2`, `docs/app-guide.md`, `examples/app`, `tests/vm/test_websites.py`.

- [ ] Tests first: a visitor's own `X-Request-ID` is replaced; the app gets the same ID that is in Caddy's log; a request to `/x?token=secret` with a cookie leaves neither in the log; the line has the app, its A/B version, the status and the duration.
- [ ] One `log` per website: JSON, without request headers, response headers, and everything from the `?` on.

### Task 3: The collector (M2, M4, M5, M6, M7)

**Files:** create `roles/collector/` with `templates/config.alloy.j2` and `alloy.service.j2`, `tests/vm/test_monitoring.py`; modify `tests/vm/start`, `tests/vm/outside/prepare`, create `tests/vm/outside/prepare-grafana`.

- [ ] First the trials of the spec, on the server: reading Docker's log folder through a mount that maps its owner to the account `alloy`, and an hour at 256 MB. If the mount does not work, the fallback is one capability in a unit that sees nothing but that folder and the journal.
- [ ] The second test machine gets Prometheus, Loki, Grafana and Mailpit, all pinned with checksums, and 1 GB more memory.
- [ ] Tests first: a line of each kind arrives with its labels; the review focus above; stop the collector, fill its disk limit and cut the network, and the apps answer as fast as before; with its rights nobody reads `/srv/apps/*/secrets`, `/etc/vps-backup` or Docker's socket.
- [ ] Each app may send 50 lines a second, with a burst of 2,000. Dropped lines are counted.

### Task 4: Alerts and dashboards (M1, M8)

**Files:** create `monitoring/`, `roles/grafana/`, `tests/repo/test_alerts.py`.

- [ ] Tests first: every alert of the design exists, names a number from the table above and says what to do; no two have the same name; every number in a dashboard is in the table too.
- [ ] Alerts name their contact point themselves, so the owner's other settings in Grafana stay as they are. One that always fires calls the heartbeat address every 5 minutes.
- [ ] On the server: each alert is triggered on purpose, and the email arrives at Mailpit. Changing a rule by hand in Grafana is reported by `bin/verify` and undone by `bin/apply`.

### Task 5: Checks from outside (M3)

**Files:** create `roles/grafana/tasks/checks.yml`, `filter_plugins` only if Jinja cannot say it clearly, `tests/repo/test_outside_checks.py`, `tests/vm/outside/fake_checks.py`.

- [ ] Tests first, for 1 to 7 websites: the intervals of the design, and never more than 100,000 checks in 31 days; a third `every_minute` is refused; a staging copy gets no check; a removed app loses its check, and checks that the owner made by hand stay.

### Task 6: The long-term copy (M9, M10)

**Files:** create `roles/server_programs/files/vps_backup/archive.py`, `bin/archive`, `playbooks/archive.yml`, `tests/repo/test_archive.py`; modify `storage.py`, `settings.py`, `roles/backup`.

- [ ] Tests first: visitor addresses are shortened to `/24` and `/48` in every address field, also in IPv4-in-IPv6 form; lines of an hour are complete when the log was rotated in it; an hour that was missed is saved by the next run; the weekly clean-up keeps 13 months and does not touch the copies of the apps; a restore never picks an archive.
- [ ] `bin/archive ../my-servers web1 2027-01-15` brings one day to the operator's computer.

### Task 7: Checks, guides, load test and secrets (H6, R5, S4)

**Files:** create `verify/test_monitoring.py`, `tests/vm/test_verify_catches_monitoring.py`, `tests/vm/test_secrets.py`, `tests/vm/load_test.py`; modify `docs/setup.md`, `docs/app-guide.md`, `README.md`, `CLAUDE.md`, `examples/config`.

- [ ] `bin/verify` fails when the collector is stopped, nothing arrived in Grafana for 5 minutes, an alert is missing or changed, a token has too many rights, or the heartbeat was not called.
- [ ] Load test: the example app with PostgreSQL on 2 processors and 4 GB, with rising numbers of visits until half of them take longer than half a second.
- [ ] Every secret in the setup guide is replaced the way the guide says. The new one works, and the old one does not.

### Task 8: Review and full run

- [ ] One light review by a fresh reviewer, then the fixes, each with a test that failed first.
- [ ] One full server run from fresh machines, the time limit of the GitHub job, and the note to the owner to push.
