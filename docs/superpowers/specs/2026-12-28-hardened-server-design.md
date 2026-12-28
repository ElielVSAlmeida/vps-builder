# Design: hardened server (phase 1)

Status: approved by the owner · 2026-12-28

Covers A1 to A7, N1, N2, H1 to H6, S1 and S3 of [the PRD](../../PRD.md).

## Intent

One command turns a fresh Ubuntu 26.04 server into a hardened one that only its owner can log in to, through WireGuard. `verify` then proves it from outside the server.

**Not in this phase:** Docker, Caddy, apps, backups, monitoring.

**It has failed if** it locks the operator out, or `verify` passes while something is unsafe or was not tested.

## What the operator does

1. Copies `examples/config/` into a new private repo and fills in the servers, people and devices.
2. Creates an age key and keeps an offline copy of it (S3).
3. Imports a WireGuard config on their computer and turns the tunnel on. The tool never changes that computer.
4. Runs one command, which asks for their `sudo` password:

   ```sh
   bin/apply ../my-servers
   ```

5. Runs `verify`, then does the by-hand checks: web console login (A6), provider firewall (N2) and offline key copy (S3).

The same command is used for the first run, later changes and a rebuild.

## Private config repo (S1)

```text
my-servers/
  .sops.yaml                      which files are encrypted, and for which age keys
  inventory.yml                   server names and public addresses
  group_vars/all.yml              people and their devices: public keys only
  host_vars/web1/main.yml         time zone, tunnel addresses
  host_vars/web1/secrets.sops.yml the server's WireGuard key, and password hashes
  .github/workflows/check.yml     secret scan, plus "every .sops.yml file is encrypted"
```

- The server's WireGuard key is created here and not on the server, so a rebuilt server keeps its key and no device needs a new config.
- `sudo` passwords are typed at each run and never stored. The repo holds only their hashes.

## What a run does

1. **Refuse** the operator's own computer, any system other than Ubuntu 26.04, and a server without a time zone (A7, D2, H2). A7 compares the machine IDs of both ends, so it also catches `127.0.0.1` over SSH.
2. **Connect** through the tunnel if the server answers there, otherwise through its public address. Both must show the same SSH host key.
3. **Create people** from the config (A2, A3, A5): one account each, one SSH key per device, `sudo` with a password. Anyone removed from the config loses their account and keys.
4. **Harden** with `devsec.hardening` (H1).
5. **Set updates and logs** (H2, H5). This comes before WireGuard, so that no other service still has to restart after the tunnel does.
6. **Set up WireGuard and the firewall:** deny all inbound traffic except 80, 443 and the WireGuard port, on IPv4 and IPv6 (N1). Public SSH stays open until the next step.
7. **Close public SSH** as described below (A1, A4).
8. **Remove the provider's default account** and root's SSH keys, once an admin login through the tunnel has worked. Hardening leaves that account with password-free `sudo`, which breaks A5.

### Never locking the operator out (A4)

Whenever a run changes WireGuard, SSH or the firewall, including later runs:

1. Start a 5-minute timer on the server that reopens public SSH, for key logins only. It survives a reboot.
2. Apply the change.
3. Make a new login through the tunnel. If it fails, stop with an error and let the timer reopen SSH.
4. Close public SSH, make another new login, then cancel the timer.

If nothing changed, no timer starts and the run reports `changed=0`.

The timer cannot help when nobody's key or password is accepted, or when a run is interrupted. So two more rules, added after the review:

- **Your own login is proven before hardening.** On the first run, right after creating people, the run logs in with your name and uses `sudo`. If that fails it stops there, while the provider's account still works. A repeated run uses the provider's account for as long as it works, so it can correct a wrong key or password.
- **An interrupted run is noticed.** Services restart at the end of a run, so stopping halfway leaves new settings on the disk and old ones running. A run marks itself as unfinished in `/run` and removes the mark at the end. The next run that finds the mark repeats those restarts and proves the login again, and `verify` fails until then.

## Approaches considered

**Limiting SSH to WireGuard**

- **Firewall only (picked by the owner).** SSH starts even when the tunnel does not, and the undo changes one firewall rule. If the firewall is ever off, key-only SSH is public, and `verify` reports it.
- **Firewall, plus SSH listening only on the tunnel address.** A second barrier, but a tunnel problem at boot locks the operator out.

**Firewall tool**

- **ufw (chosen).** Already on Ubuntu, and both dev-sec and Ansible support it. Docker bypasses it, which phase 2 handles with `DOCKER-USER`.
- **Hand-written nftables rules.** One file to review, but more custom security code, next to the iptables rules Docker adds.

**Testing from outside**

- **Two linked test VMs (chosen).** The second is both the outside world and the operator's WireGuard device. Needs no root and covers IPv6.
- **One VM, as now.** Only its SSH port is reachable, so it cannot prove A1 or N1.

## Settings chosen

| Item | Value | Why |
|---|---|---|
| Updates (H2) | Install from 02:00; reboot at 04:00 if needed | Leaves an hour before the window closes |
| Logs (H5) | systemd journal, 30 days, 1 GB cap; `rsyslog` removed | One copy with one limit. Ubuntu's `rsyslog` files rotate on their own schedule |
| Password expiry (H1 exception) | Off for admins | An expired password also blocks key logins |
| IP forwarding (H1 exception) | Stays off until phase 2 | Only Docker needs it |

Exceptions to dev-sec live in one file, each with its reason.

## Proof

`verify` has one test per ID and exits with an error if any fails. It scans every TCP port over IPv4 and IPv6, and tests the WireGuard port with a real tunnel login. It also compares the listening services with an allowlist (H3) and checks AppArmor and the clock (H4). A check that could not run counts as a failure, for example when the operator's computer has no IPv6; a flag can accept that openly.

The test machines also prove: a broken tunnel ends with public SSH open again (A4), a removed key is refused (A3), the server is reachable after a reboot, one setting broken on purpose makes `verify` fail (H6), and a second run reports `changed=0`.

A6, N2 and S3 need a real provider and a person. They stay on the checklist, and the tests do not claim them.

## Already tried

On throwaway machines, 2026-12-28, with `devsec.hardening` 11.0.0 and ansible-core 2.22.1:

- The first run took 279 s. The second, using `sudo-rs` with a password, reported `changed=0`.
- After a reboot, SSH came back in 24 s and the server still answered on both IPv4 and IPv6.
- A timer reopened public SSH without help.
- An outside scan of all 65,535 TCP ports took 28 s, with IPv4 and IPv6 at the same time, and found none open.

**Not tried yet:** the WireGuard tunnel itself, `auditd` and the password-quality package, because the machines could not download packages; and SOPS.

## Left to the builder

Role names and file layout, tunnel address range, how the account and firewall data is structured, how the test machines start faster, and the wording of messages.
