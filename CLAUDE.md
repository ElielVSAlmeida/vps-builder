# vps-builder

<!--
For maintainers (HTML comments are not loaded into Claude's context):
- This file loads in every session. Keep it under 100 lines.
- Add a line when Claude got something wrong twice, or could not learn it from the code.
- Delete a line once a linter, hook or test enforces it.
-->

Ansible project that turns a fresh Ubuntu 26.04 VPS into a hardened host running several Docker apps behind Caddy.

`docs/PRD.md` is the source of truth. Requirements have IDs (A1, N4, S7...). Read the relevant section before starting work, and name the IDs you are covering. If the work needs a decision in the PRD to change, ask first, then update the PRD in the same change.

## Boundaries

- This computer belongs to the operator; it is not a server. Do not run playbooks against `localhost`, install packages, or change its SSH, firewall or Docker settings. Ask before installing any tool.
- Run against a real server only when the user names that server and asks for the run. Show `--check --diff` output first.
- Ask before creating, resizing, deleting or changing anything at a hosting provider, Cloudflare, GitHub settings or the backup storage.
- This repo must always be safe to make public (S7). No secrets, even encrypted, and no real IP addresses, domains, server names or emails, in files, commit messages or CI logs. Real values belong in the separate private config repo.
- In examples and tests, use `192.0.2.0/24`, `2001:db8::/32` and names under `example.com`. Generate keys during the test.
- If a secret ever reaches a commit, stop and tell the user. It has to be replaced; deleting the file is not enough.

## Commands

When a lint, test or `verify` command is added, write the exact command here in the same change.

- Set up a clone: follow `README.md`. Without it, the commit check (S7) is off.
- Install the pinned tools: `uv sync --locked`, `tools/install` and `uv run --locked ansible-galaxy collection install --no-deps -r requirements.yml`
- Test the repo itself: `uv run --locked pytest tests/repo`
- Scan the whole history for secrets: `.githooks/scan-history`
- Check the scan rules after editing `.betterleaks.toml`: `.tools/betterleaks config check .betterleaks.toml`
- Lint Ansible: `uv run --locked ansible-lint --offline`
- Start the two test machines: `tests/vm/start` (under a minute with KVM). Stop them: `tests/vm/stop`
- Run every server test on them: `uv run --locked pytest tests/vm`
- The same without installing again, after a run that installed: add `--reuse-install`. Never use it to prove a change to a role.
- Return the test machines to a saved state: `tests/vm/snapshot load fresh`, or `installed`
- Harden the servers of a config repo: `bin/apply CONFIG_FOLDER`
- Only the apps, a few minutes faster: `bin/apply CONFIG_FOLDER --tags apps`
- Only `verify`: `bin/verify CONFIG_FOLDER`
- Replace the data of an app, or of all apps, with a backup: `bin/restore CONFIG_FOLDER SERVER [APP]`
- Go back to the release of an app from before: `bin/rollback CONFIG_FOLDER SERVER APP [VERSION]`
- Get the logs and numbers of one day from the last 13 months: `bin/archive CONFIG_FOLDER SERVER YYYY-MM-DD`

Never commit with `--no-verify`.

## How the global rules apply here

The user's global CLAUDE.md still applies. Most of this project is Ansible, so read its code rules this way:

- **Function, single responsibility:** one concern per task file. Split a role when it covers two PRD sections.
- **Explicit types:** every role input is declared with a type and description in `meta/argument_specs.yml`.
- **Every function gets a test:** every requirement gets a `verify` check named after its ID.
- **Mock external I/O:** applies to Python code, if any is added. Roles are tested on a real virtual machine, because a mocked firewall or kernel proves nothing.
- **Errors include the offending value:** yes, except for secrets. For those, name the variable and never print its value.
- **Never script a file edit:** on servers, render the whole file with `template`. Avoid `lineinfile`, `replace` and `sed`.
- **Generated or hand-edited, never both:** files on a server are generated. Fix the role and run it again; never edit them on the server.
- **Do not build what exists:** use `devsec.hardening` or an existing Ansible module before writing tasks, and tasks before writing a custom module.

## Ansible rules

- Use full module names, such as `ansible.builtin.template`. Target the `production` profile of ansible-lint.
- Prefix role variables with the role name (`caddy_version`), and internal ones with two underscores (`__caddy_config`). No dashes in role names.
- Put user settings in `defaults/main.yml` and fixed values in `vars/main.yml`. A setting without a safe default, such as the time zone, stays undefined and fails with a clear message.
- Start templates with `{{ ansible_managed | comment }}` and leave out timestamps, which would report a change on every run.
- Use `validate:` for files that can lock someone out, such as `sshd_config` and `sudoers`.
- Restart services through handlers. Give every `command` or `shell` task a `changed_when` and a comment on why no module fits.
- Set `no_log: true` on every task that handles a secret.
- Pin exact versions of collections, packages from outside Ubuntu, container images (by digest) and CI actions (by full commit SHA). Docker's own packages are the one exception: they update at night within their major version, so that security fixes do not wait for a person.
- A new database or service for apps is a new folder in `roles/apps/adaptors` and one line in the app guide. Its `README.md` tells how.
- `docs/app-guide.md` is copied into other repos, so it must make sense without this one. Change it together with `examples/app` and the rules in `roles/app_config`.

## Traps

Easy to get wrong, and each one leaves a server open or unreachable:

- **ufw does not protect containers.** Docker sends their traffic around it. Use the `DOCKER-USER` chain, for IPv4 and IPv6.
- **`DOCKER-USER` sees the container's port, not the public one.** Match the public port with `conntrack --ctorigdstport`.
- **Binding containers to `127.0.0.1` takes two Docker settings:** `ip` covers only the default network; Compose networks need `default-network-opts`.
- **Stay on Docker's iptables backend.** Its nftables backend is experimental and has no `DOCKER-USER` chain.
- **Turn on `userns-remap` before the first container.** Turning it on later hides existing images and containers. It does not work with `--network=host` or `--pid=host`.
- **dev-sec turns off IP forwarding, which Docker needs.** Set `net.ipv4.ip_forward: 1` in `sysctl_overwrite`.
- **dev-sec's password expiry also blocks SSH key logins** once the password expires. Set the expiry on purpose for the admin account.
- **SSH on the WireGuard address can fail at boot** if the tunnel is not up yet. Test every SSH or WireGuard change with a reboot.
- **Ubuntu can run SSH through `ssh.socket`,** where restarting `ssh.service` does not apply a new port or address. dev-sec switches back to the plain service, so check which one is active.
- **Never close public SSH before a new login through WireGuard works** (A4). Schedule the automatic undo before making the change.

## Proving it works

- Write the `verify` check first and watch it fail on a server without the change.
- Test firewall rules from outside the server, on IPv4 and IPv6. Reading the rules is not proof.
- A second run must report `changed=0`.
- Do not call a requirement done without showing the output of its check. If something was not tested, say so.
- Before configuring a tool, read the official docs for the version in use. Confirm anything the PRD marks as unconfirmed before building on it.
