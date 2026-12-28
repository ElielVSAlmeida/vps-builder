# Docker Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Adding an app to a hardened server means adding one file to the config repo; apps get HTTPS, databases and background jobs, and cannot reach each other or the operator.

**Architecture:** `app_config` reads and refuses app files before any connection. After access is secured, `docker`, `apps`, `web` and `old_apps` bring the platform up. Everything about one database lives in one folder under `roles/apps/adaptors/`. `verify` starts short-lived probe containers to prove isolation.

**Tech Stack:** Docker 29 (from 29.10.2), Compose 5, Caddy 2.11.9, community.docker 5.4.2, PostgreSQL 18, Redis 8.12, ClickHouse 26.8 LTS.

**Spec:** [2026-12-28-docker-platform-design.md](../specs/2026-12-28-docker-platform-design.md)

## Global Constraints

- Only throwaway VMs. Never `localhost`, a real server, GitHub settings or a provider.
- Examples and tests use `192.0.2.0/24`, `2001:db8::/32` and `example.com`; keys are generated during the test (S9).
- Full module names, role-prefixed variables, `argument_specs.yml` for every role, `no_log` on secrets.
- Images by digest, collections by commit, Docker's packages by major version (H2, approved by the owner).
- A second run reports `changed=0`. `--check` works on a fresh server.
- No role, template or check outside `roles/apps/adaptors/` names a particular adaptor.
- Commit messages are under 4 words and unsigned.

## Names used everywhere

**App file** `apps/<server>/<app>.yml`: `image`, `domains`, `port`, `health`, `user`, `memory`, `cpus`, `processes` are required. Optional: `command`, `writable`, `scratch`, `environment`, `secrets`, `needs`, `workers`, `upload_limit` (10MB), `response_timeout` (60s). A worker has `command`, `memory`, `cpus`, `processes`. A need has `memory` and optionally `cpus`.
**App secrets** `apps/<server>/<app>.sops.yml`: one value per name in `secrets`, plus `<adaptor>_password` for each need.
**Per server:** `web_mode` (`cloudflare` or `direct`), `cloudflare_client_ca`, and for tests `cloudflare_addresses`, `web_acme_directory`, `web_acme_root`.
**Facts:** `apps` (list of app files, each with `name`), `app_secrets` (app name to values, never printed).
**On the server:** `/srv/apps/<app>/{compose.yml,secrets/,adaptors/,data/}`, `/srv/caddy/`. Compose project `app-<app>`, networks `app-<app>_edge` and `app-<app>_private`. User range 1000000 to 1065535.

**Adaptor** `roles/apps/adaptors/<name>/adaptor.yml`: `image`, `port`, `user`, `data`, `ready`, `least_memory`, `processes` are required. Optional: `command`, `environment`, `scratch`, `files` (template to path), `open_files`, `stop_seconds`, `change_password`.

Role order: `config_check`, **`app_config`**, `connection`, `server_check`, …, `wireguard`, `firewall`, `ssh_lockdown`, **`swap`**, **`docker`**, **`apps`**, **`web`**, **`old_apps`**. The new ones come after `ssh_lockdown`, so a broken app cannot get in the way of a safe login.

## Review Focus

1. An app that never becomes healthy: the run fails, names the app and shows its last log lines; the other apps keep running. (Task 5)
2. A database password is changed in the config: the app still gets in, although the database only reads its password when it is created. (Task 6)
3. An app is removed or renamed: its containers and network go, its data stays, Caddy keeps serving the rest. (Task 7)
4. A run stops between writing Docker's settings and restarting it: the next run finishes the job. (Task 3)
5. `web_mode: cloudflare` with an expired or missing zone certificate: refused before the run, reported by `verify` 30 days early. (Tasks 2 and 8)

---

### Task 1: Test machines that can play the internet

**Files:** Modify `tests/vm/start`, `tests/vm/make_config.py`, `tests/vm/bench.py`. Create `tests/vm/outside/Caddyfile`, `examples/app/deploy/blog.yml`.

**Produces:** `bench.fetch(url: str, *options: str) -> Result` (curl on `outside`, trusting the test CA). `outside` runs a certificate authority on `192.0.2.20:8443` and a stand-in for Cloudflare that connects from `192.0.2.21`.

- [ ] `web1` gets 3 GB. `make_config` adds the test CA, the Cloudflare zone certificate, `web_mode: cloudflare`, and two apps: `blog` (all adaptors, one worker) and `shop` (none).
- [ ] The apps are public images with a `command`, so no registry is needed. `blog` answers `/healthz` and reports what it can read and reach.
- [ ] Commit.

### Task 2: App files and refusals (C2, C3, C4, R1, R2, S2)

**Files:** Create `roles/app_config/**`. Modify `roles/server_check`, `playbooks/site.yml`, `tests/vm/test_refusals.py`.

- [ ] Tests, each expecting a message with the app, the setting and the value, and no change: unknown word `privileged`, user 0, image without digest, missing `memory`, wrong memory format, unknown adaptor, adaptor below `least_memory`, secret without value, secret value nobody uses, a domain used twice, memory over the server's minus 1 GB, Cloudflare mode without a certificate, a file that is not `.yml`. Watch them fail.
- [ ] Build the role with an argument spec, which already refuses unknown words. Commit.

### Task 3: Docker, swap and updates (C1, N3, R1, R3, R4, H2)

**Files:** Create `roles/docker/**`, `roles/swap/**`, `verify/test_docker.py`. Modify `requirements.yml`, `inventory/group_vars/servers/hardening.yml`, `roles/unfinished_run/vars/main.yml`, `roles/updates/templates/apt.conf.j2`, `CLAUDE.md`.

- [ ] Write the checks first: remapped users with the fixed range, `overlay2`, ports on `127.0.0.1` on both kinds of network (start a probe container), log caps, no TCP listener, nobody in the `docker` group, updates within version 29 at night, swap, weekly clean-up. They fail on a phase 1 server.
- [ ] Build the roles. Checks pass. Commit.

### Task 4: Firewall for containers (N4, N5, N7, N8)

**Files:** Modify `roles/firewall/**`, `verify/test_network.py`, `verify/port_scan.py`. Create `roles/firewall/templates/{after.rules,after6.rules,container_rules}.j2`, `verify/probe.py`.

- [ ] Checks first: a probe on public port 9999 answers on the server but not from outside, on IPv4 and IPv6; a probe container's attempts to reach the metadata address and a device in the tunnel are counted by our rule.
- [ ] VM test: a real listener on `outside`'s tunnel address is reachable from the server and not from an app.
- [ ] Render ufw's whole `after.rules` files, checked with `iptables-restore --test`. Commit.

### Task 5: Apps (C2, C3, R1, S2)

**Files:** Create `roles/apps/**` (without adaptors), `verify/test_apps.py`.

- [ ] Checks first, for every running container: non-root, no capabilities, read-only, limits set, no Docker socket, only its own folders mounted, no secret value in its environment.
- [ ] Build the Compose template and tasks, then wait up to 60 seconds for `health`. Commit.

### Task 6: Adaptors (N6)

**Files:** Create `roles/apps/adaptors/{postgres,redis,clickhouse}/**`, `roles/apps/adaptors/README.md`, `tests/repo/test_adaptors.py`, `tests/vm/test_adaptors.py`.

- [ ] One test per rule, run for every folder found: complete description, pinned digest, no root; wrong password refused; data survives a restart; a changed password works; other apps and the internet out of reach.
- [ ] Build the three adaptors. Commit each one separately.

### Task 7: Caddy (D7, W1, W2, N5)

**Files:** Create `roles/web/**`, `roles/old_apps/**`, `verify/test_web.py`, `verify/web_check.py`, `tests/vm/test_web.py`.

- [ ] Checks first: trusted certificate, redirect, default headers, request limit; in Cloudflare mode a direct request gets no answer, and one from a Cloudflare address without the certificate is refused.
- [ ] Build both roles. VM tests: visitor addresses arrive, `direct` mode, removing an app. Commit.

### Task 8: Verify and sabotage

**Files:** Modify `verify/**`, `tests/vm/test_verify_catches.py`, `tests/vm/test_install.py`, `tests/vm/test_preview.py`.

- [ ] Break one thing per new ID and see `verify` report it. Second run `changed=0`, preview on a fresh server, restart. Commit.

### Task 9: App guide and example

**Files:** Create `docs/app-guide.md`, `examples/app/**`, `tests/vm/test_example_app.py`. Modify `docs/setup.md`, `README.md`.

- [ ] Test: the example builds, runs under the guide's Compose file, and that file has the same restrictions as the server's template.
- [ ] Write the guide for a new and an existing app. Commit.

### Task 10: Whole suite and review

- [ ] Full `tests/repo`, lint, `tests/vm`. Fresh reviewer over the branch. Fix, rerun, commit.
