# Hardened Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command hardens a fresh Ubuntu 26.04 server so that only its owner can log in, through WireGuard, and `verify` proves it from outside.

**Architecture:** `bin/apply` and `bin/verify` run Ansible and pytest against a private config repo. The playbook is a list of small roles around `devsec.hardening`. Tests run on two linked VMs: `web1` is the server, `outside` is the internet and the operator's WireGuard device.

**Tech Stack:** ansible-core 2.22.1, devsec.hardening 11.0.0, community.sops 2.5.2, SOPS 3.13.3, age 1.4.0, pytest + Testinfra, QEMU.

**Spec:** [2026-12-28-hardened-server-design.md](../specs/2026-12-28-hardened-server-design.md)

## Global Constraints

- Only throwaway VMs. Never `localhost`, a real server, GitHub settings or a provider.
- Examples and tests use `192.0.2.0/24`, `2001:db8::/32` and `example.com`; keys are generated during the test (S9).
- Full module names, role-prefixed variables, `argument_specs.yml` for every role, `no_log` on secrets.
- Every download is pinned by checksum or commit SHA.
- A second run reports `changed=0`.
- Commit messages are under 4 words and unsigned.

## Names used everywhere

Config repo: `people` (list of `name`, `devices`), each device `name`, `ssh_key`, `wireguard_public_key`, `wireguard_address`. Per server: `public_ipv4`, `public_ipv6`, `provider_user`, `time_zone`, `wireguard_address`. Encrypted: `wireguard_private_key`, `people_password_hashes`.

Role order in `playbooks/site.yml`: `guard`, `connection`, `undo_timer`, `people`, `devsec.hardening.os_hardening`, `devsec.hardening.ssh_hardening`, `wireguard`, `firewall`, `ssh_lockdown`, `updates`, `logs`. Tag `access` covers everything except dev-sec, `updates` and `logs`.

## Review Focus

1. The operator forgets to turn the tunnel on: the first run stops with a clear message, public SSH still works, and running again finishes the job. (Task 4)
2. Two devices share a tunnel address or key, which would silently cut one off: refused before any change. (Task 2)
3. The operator's SSH agent offers several other keys first: login still works. (Task 5)
4. A person, not just a device, is removed: the account and home folder go. (Task 4)
5. The scan never reaches the server, so every port looks closed: `verify` fails and says so. (Task 6)

---

### Task 1: Pinned tools and collections

**Files:** Create `tools/install`, `requirements.yml`, `tests/repo/test_pins.py`. Delete `.githooks/install-scanner`. Modify `ansible.cfg`, `README.md`, `.github/workflows/check.yml`.

**Produces:** `.tools/{betterleaks,sops,age,age-keygen}`; `collections/`.

- [ ] Write `test_S5_every_collection_is_pinned_to_a_commit`: each `requirements.yml` entry has `type: git` and a 40-character hex `version`. Run it; it fails because the file is missing.
- [ ] Move the scanner installer to `tools/install` and add SOPS and age through one shared `fetch URL SHA256 FILE` function.
- [ ] Add `requirements.yml` with ansible.posix, community.general, community.crypto, community.sops and devsec.hardening by commit; install with `--no-deps`.
- [ ] Run `tools/install`, install the collections, run `tests/repo`. Commit.

### Task 2: Config repo, test bench and refusals

**Files:** Create `examples/config/**`, `inventory/**`, `bin/apply`, `bin/environment`, `roles/guard/**`, `tests/vm/make_config.py`, `tests/vm/bench.py`, `tests/repo/test_example_config.py`. Modify `tests/vm/start`, `tests/vm/stop`, `tests/vm/test_refusals.py`, `playbooks/site.yml`.

**Produces:** `bin/apply CONFIG_DIR [ansible-playbook options]`; `make_config.build(folder: Path) -> None`; `bench.apply(*options: str) -> CompletedProcess[str]`, `bench.on(machine: str, script: str) -> CompletedProcess[str]`.

- [ ] `tests/vm/start` boots `web1` (`192.0.2.10`, `2001:db8::10`) and `outside` (`.20`, `::20`) together. `outside` gets its WireGuard tunnel from its first-boot network settings. Ansible reaches `web1` only through `outside`.
- [ ] Write the refusal tests, each asserting a non-zero exit, a message naming the offending value, and no change: another Ubuntu version (D2), `web1` claiming this computer's machine ID (A7), no time zone (H2), two devices with one tunnel address, a person without a password hash. Watch them fail.
- [ ] Write `test_S9_example_has_the_same_settings_as_the_tested_config`.
- [ ] Build the `guard` role. Refusal tests pass. Commit.

### Task 3: People

**Files:** Create `roles/connection/**`, `roles/people/**`, `verify/test_access.py`.

**Produces:** facts `ansible_host`, `ansible_user`, `connection_through_tunnel: bool`; group `vps-admins`.

- [ ] Write the A2, A3 and A5 checks and watch them fail: no root or password login; accounts, SSH keys and WireGuard peers equal the config; no `NOPASSWD`; `sudo -n true` is refused; a `sudo` command is in the log.
- [ ] `connection` tries the tunnel, then the public address as an admin, then as `provider_user`, one login attempt each, because OpenSSH blocks an address after repeated failures.
- [ ] `people` creates accounts, renders each `authorized_keys` whole, and removes members of `vps-admins` who are not in the config. Commit.

### Task 4: Tunnel, firewall and the undo

**Files:** Create `roles/{undo_timer,wireguard,firewall,ssh_lockdown}/**`, `verify/test_network.py`, `tests/vm/test_access_changes.py`.

**Produces:** units `vps-undo.timer` and `vps-undo.service`; `undo_timer_delay` (default `5min`).

- [ ] Write the tests and watch them fail: tunnel off on the first run (Review Focus 1); a wrong device key ends with public SSH open again (A4); a removed device and a removed person are refused (A3); the provider's account is gone.
- [ ] `undo_timer` installs the units and one handler that starts the timer. It runs before every handler that restarts SSH or WireGuard.
- [ ] `ssh_lockdown`: run handlers, log in anew through the tunnel, start the timer, close public SSH, log in anew again, stop the timer, remove the provider's account and root's keys.
- [ ] Tests pass. Commit each role separately.

### Task 5: Baseline, updates and logs

**Files:** Create `inventory/group_vars/servers/hardening.yml`, `roles/updates/**`, `roles/logs/**`, `verify/test_server.py` additions.

- [ ] Write the H1 to H5 checks and watch them fail. H2: next install and any reboot fall between 02:00 and 05:00 in `time_zone`. H3: listening services equal an allowlist. H5: 30 days, 1 GB, no `rsyslog`.
- [ ] Add dev-sec with every exception and its reason in `hardening.yml`, including more SSH key attempts per login (Review Focus 3).
- [ ] Add `updates` and `logs`. Second run reports `changed=0`. Commit each.

### Task 6: `verify`

**Files:** Create `bin/verify`, `verify/port_scan.py`, `verify/conftest.py`, `tests/repo/test_port_scan.py`, `tests/vm/test_verify_catches.py`.

**Produces:** `bin/verify CONFIG_DIR [pytest options]`; pytest options `--scan-through COMMAND` and `--accept-no-ipv6-scan`; `port_scan.scan(address: str, ports: Iterable[int]) -> ScanResult(opened, refused)`.

- [ ] Test the scanner against local sockets, then the A1 and N1 checks. Ports 80 and 443 must answer, or the scan did not reach the server (Review Focus 5).
- [ ] Break settings on purpose, one at a time, and assert that the matching check fails (H6). Commit.

### Task 7: Full check, CI and guide

**Files:** Modify `tests/vm/check`, `.github/workflows/check.yml`, `CLAUDE.md`, `README.md`. Create `docs/setup.md`.

- [ ] `tests/vm/check`: refusals, first run, reboot, `verify`, second run with `changed=0`, access changes, broken settings.
- [ ] `docs/setup.md`: the operator's steps, and the by-hand checklist for A6, N2 and S3.
- [ ] Run everything on fresh machines. Commit.
