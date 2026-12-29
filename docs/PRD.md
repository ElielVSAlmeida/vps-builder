# PRD: vps-builder

Status: draft for review · 2026-12-28 · Name `vps-builder`

## 1. Summary

vps-builder turns a freshly rented Linux server into a hardened host that runs several Docker apps and serves them to the public internet. It sets up the server, HTTPS, deploys, backups and monitoring from one configuration, and it can be run again at any time without breaking what is already there.

It runs from the operator's computer over SSH. It never changes that computer.

**Who it is for:** anyone who rents a VPS and wants to host public websites safely without being a full-time system administrator.

**Why it is needed:** most hardening guides stop before Docker, and Docker undoes part of their work. Docker's own documentation says published container ports bypass the `ufw` firewall [1].

## 2. Goals, non-goals, anti-goals

**Goals**

1. A fresh server reaches the full baseline with one command, in under 30 minutes.
2. Many isolated apps share one server. Adding an app means adding one config file.
3. Every security requirement has an automated pass/fail check.
4. The whole setup runs for $20 a month or less.
5. It works with public and private GitHub repositories.

**Non-goals**

- Building the websites, or fixing flaws in their code.
- Kubernetes, Docker Swarm, or running one app across several servers. Separate copies are fine, for example one server per country, each with its own data.
- Analysing the results of an A/B test. The server splits the visitors (P8); the app records and compares.
- Formal certification (CIS, PCI DSS, ISO 27001) or legal compliance work.
- A web dashboard for managing the server.

**Anti-goals** (it has failed if any of these happen)

- It locks the operator out of their own server.
- It reports success while a port or setting is still unsafe.
- It only works for its author, or only with one hosting provider.

## 3. Targets

| Target | Value | Source |
|---|---|---|
| Planned downtime at night | 1 hour maximum | Owner |
| Daytime interruption (deploy, restart, crashed container) | 2 minutes maximum | Owner |
| Data loss | 1 hour maximum | Owner |
| Monthly cost | $20 maximum | Owner |
| Rebuild after losing the whole server | 1 hour, day or night | Owner |
| Response time, reference app at 50 requests/s | 95% under 300 ms | Owner |

**The 2-minute target does not cover losing the server itself.** With one VPS, a daytime hardware or provider failure means building a new server and restoring the backup, and the owner accepted 1 hour for that case. A second server with automatic failover is out of scope.

## 4. Key decisions

| # | Decision | Reason |
|---|---|---|
| D1 | Ansible, reusing the `devsec.hardening` collection | Safe to re-run; the collection is maintained and lists Ubuntu 26.04 [2] |
| D2 | Ubuntu 26.04 LTS only at first | One OS tested well; Debian 13 can follow |
| D3 | Private tool repo, plus a separate private config repo per user | Server details never mix with the tool, so it can be shared or made public later without cleaning its history |
| D4 | WireGuard for admin access | Tailscale's free plan is for non-commercial use only [3] |
| D5 | Docker with `userns-remap` | Root in a container is not root on the server; rootless mode loses AppArmor [4] |
| D6 | Docker's default iptables backend | Its nftables support is still experimental [5] |
| D7 | Caddy as the only public container | Automatic HTTPS without access to the Docker socket |
| D8 | Cloudflare in front by default, with a `direct` mode | One small server cannot absorb a large DDoS attack |
| D9 | GitHub CI builds and publishes; the server fetches the release itself | A stolen CI secret cannot be used to log in to the server |
| D10 | Hosted monitoring for live views and alerts, plus a 13-month copy in the owner's storage (M8, M9) | Alerts still work when the server is down, and the owner keeps the history |
| D11 | The shared deploy workflow (P1) lives in its own small public repo | A public app repo cannot use a workflow stored in a private repo [15] |
| D12 | The server downloads private images with a token from a second GitHub account that can read only the app images | GitHub's registry documents only classic tokens [16], and we found no way to limit one to a single image |
| D13 | `verify` is written with pytest and Testinfra, one test per requirement ID | One run reports every failure instead of stopping at the first |

**About D9.** GitHub CI does all the work either way: test, build, scan, sign and publish. Only the last step differs.

- **CI logs in and deploys:** starts immediately and shows the result in GitHub, but every app repo must hold a private-network key and an SSH key for the server.
- **The server fetches the release (chosen):** starts up to 1 minute later and reports the result by alert, but no repo holds a key to the server.

In March 2026 the popular Trivy GitHub Action was hijacked in an attack that exposed CI secrets [6]. With the second option, a similar attack could not log in to the server. It could still publish a bad release if it took over the build itself, which S5 and S6 make harder.

### Approaches considered

- **Ansible with an existing hardening collection (chosen).** Least custom security code and safe to re-run. The operator has to install Ansible.
- **Shell scripts.** Nothing to install, but re-running safely, testing and undoing changes would all be hand-built.
- **Coolify or Dokploy.** Quick deploys with a dashboard, but server hardening is still left to the user, and the dashboard uses memory and must itself be protected.

## 5. How it fits together

```text
 Visitors ──> Cloudflare ──> 80/443 ─┐
                                     │   VPS (Ubuntu 26.04)
 Operator ──> WireGuard ──> SSH ─────┤
                                     ├─ Caddy ──┬─ app A ── database A
 GitHub CI ──> image registry        │          ├─ app B ── database B
                    ▲                │          └─ app C (static)
                    └── checks ──────┤
                        every minute ├─ collector ──> hosted monitoring ──> alerts
                                     └─ backups ────> off-site storage (encrypted)
```

Each app is its own Docker Compose project. Caddy joins a separate network for each app, so apps cannot reach each other. All containers still share one kernel, so a kernel flaw could cross that boundary; an app that needs stronger isolation should have its own server.

## 6. Security requirements

### Access

| ID | Requirement | Check |
|---|---|---|
| A1 | SSH is reachable only through WireGuard | Port scan from outside |
| A2 | Key-only login; no root login; no passwords | Read the active SSH settings |
| A3 | Each person and device has its own keys; removing one is a config change and a re-run | Removed key is refused |
| A4 | Public SSH closes only after a new login through WireGuard succeeds; otherwise the change undoes itself | Test with a broken tunnel |
| A5 | `sudo` needs a password and its use is logged | Log entry exists |
| A6 | The provider's web console is documented as the emergency way in | Tried once per server |
| A7 | The tool refuses to run against the operator's own computer | Test with `localhost` |

### Network

| ID | Requirement | Check |
|---|---|---|
| N1 | Inbound traffic is denied by default on IPv4 and IPv6; only 80, 443 and the WireGuard port are open | Port scan on both |
| N2 | The provider's firewall, where one exists, is set to the same rules as far as it supports them; the server's own firewall must be enough without it | Setup checklist |
| N3 | Published container ports bind to `127.0.0.1` by default, on Docker's default network and on Compose networks | Start a test container |
| N4 | Any other public container port is blocked, even if an app asks for it | Publish port 9999, scan from outside |
| N5 | In Cloudflare mode, 80/443 accept only this site's Cloudflare traffic | Direct request is refused |
| N6 | Databases have no public port and no internet access | Connection tests |
| N7 | Containers cannot reach the provider's metadata address (`169.254.169.254`) | Request from a container |
| N8 | Containers cannot reach the operator's devices through WireGuard, or any other private address outside Docker | Request from a container to a device in the tunnel |

### Server

| ID | Requirement | Check |
|---|---|---|
| H1 | The dev-sec baseline is applied, and every exception is written down with a reason | Second run changes nothing |
| H2 | Security patches install daily; reboots and Docker upgrades happen only between 02:00 and 05:00, in a time zone that must be set for each server | Update logs; a run without a time zone is refused |
| H3 | Only expected services are listening | Compare with an allowlist |
| H4 | AppArmor is enforcing and the clock is synchronised | Status commands |
| H5 | Login, `sudo` and firewall logs are kept on the server for 30 days, with a size cap | Log settings |
| H6 | A `verify` command checks every requirement here and exits with an error if any fails | Break one setting on purpose |

### Containers

| ID | Requirement | Check |
|---|---|---|
| C1 | `userns-remap` is enabled before the first container is created | Docker info |
| C2 | The Docker socket is never mounted in a container, and the Docker API is never on the network | Policy check |
| C3 | Apps run as non-root, without extra privileges, with only the Linux capabilities they declare | Policy check |
| C4 | A deploy that breaks C2, C3 or R1 is refused with a clear message | Test with a bad app |
| C5 | Only signed images run, identified by digest and not by tag | Unsigned image is refused |
| C6 | CI scans images and blocks critical flaws that have a fix | Test with an old image |

### Secrets and supply chain

| ID | Requirement | Check |
|---|---|---|
| S1 | Secrets live only in the config repo, encrypted with SOPS and age; that repo always stays private | Secret scan in CI |
| S2 | Each app can read only its own secrets, as files, never from its image or logs | Read test between apps |
| S3 | The decryption key and backup password have an offline copy; without them, backups cannot be read | Setup checklist |
| S4 | Every secret has a written replacement procedure | Tried before release |
| S5 | CI actions are pinned to full commit SHAs | Lint rule |
| S6 | Pull requests from forks never receive secrets or publish images | Test from a fork |
| S7 | The tool repo is always safe to make public: no secrets (even encrypted), server addresses, domains, or personal emails, in files or commit details | A planted fake secret is blocked before the commit |
| S8 | CI scans the tool repo's full history on every change, and its logs never print server details or secrets | Test with a planted value |
| S9 | Examples and tests use only made-up values, with keys generated during the test | Review and secret scan |
| S10 | App images stay private; the server's login for them can only read images (D12), and only root on the server can read that login | File rights; ask GitHub what the token may do; download from a private test registry |

S7 blocks a secret before the commit because once it is in the history, deleting the file does not remove it. S8 covers CI logs because GitHub makes them visible to everyone when a repo goes public [13].

### Web, payments and personal data

| ID | Requirement | Check |
|---|---|---|
| W1 | HTTPS certificates renew automatically; HTTP redirects to HTTPS | External TLS test |
| W2 | Safe default headers, request size limits and timeouts, adjustable per app | Header test |
| W3 | Apps that take payments use a hosted checkout, so card data never reaches the server | App checklist |
| W4 | Personal data is encrypted in transit and in backups, and kept out of logs | Log sample review |

## 7. Deploys (CI/CD)

| ID | Requirement |
|---|---|
| P1 | A reusable GitHub workflow tests, builds, scans, signs and publishes an app image |
| P2 | The server checks for a new release every minute, verifies its signature, then deploys it |
| P3 | No CI credential can log in to the server |
| P4 | If the new version is not healthy within 60 seconds, the previous one is restored automatically |
| P5 | The last 3 releases stay on the server, and one command rolls back |
| P6 | A backup runs before each deploy; database changes must still work with the previous release, and with every version of an A/B test |
| P7 | Each deploy records the commit, image digest, time and result |
| P8 | A/B tests: an app can run in several versions at once, with a set share of visitors each. Visitors keep their version for 30 days, and the app is told which version it is. A server can also run one version for everybody, to test server by server |
| P9 | Staging: a private copy of an app, behind a login and with its own data, runs a version or an A/B test before visitors get it. Promoting releases the same image, without building it again |

Promoting is also how a release is approved by hand, because GitHub offers required reviewers on private repos only with Enterprise [7].

**Later phase:** zero-downtime deploys.

**The tool's own CI** runs each change on a fresh Ubuntu 26.04 virtual machine: install, `verify`, then a second run that must report no changes. This happens on pull requests and when started by hand; a push to `main` repeats only the quick checks, because the server tests take well over an hour and already ran before the merge. It reports failures but cannot block a merge, because GitHub Free has no protected branches on private repos [17]. The owner accepted this.

## 8. Monitoring and logs

The focus is the containers that serve users. On the server itself, only resources and logins are monitored.

| ID | Requirement |
|---|---|
| M1 | Per app: up or down, health, restarts, CPU, memory, requests, error rate, response time and logs |
| M2 | Server: CPU, memory, disk, network and login events only |
| M3 | Every public site is checked from outside: the two the owner chooses every minute, the others as often as the free plan has room for |
| M4 | Apps write JSON logs with a request ID; secrets and personal data are left out |
| M5 | Logs are capped on the server and searchable for 14 days in the hosted service |
| M6 | If monitoring fails, the apps keep running normally |
| M7 | The collector uses at most 256 MB of memory, measured in phase 4 |
| M8 | No lock-in: the collector is open source and uses open formats, dashboards and alert rules are files in our repo, and changing the destination is a config change |
| M9 | A compressed copy of all logs and metrics goes to the owner's own storage every hour, in an open format, and is kept for 13 months; visitor IP addresses are shortened in this copy |
| M10 | Every 3 months, one archived day is opened without using the hosted service, to prove the copy works |

**Alerts (by email):**

- **Apps:** site down for 1 minute (for sites that are checked less often: two failed checks in a row), app not answering its own health check for 2 minutes, failed deploy, container restarting repeatedly, app above 90% of its memory limit, certificate expiring within 14 days.
- **Server:** disk above 80%, sustained swap use, no data for 5 minutes, latest backup older than 45 minutes.
- **Suspicious login:** any login through the provider's console or from a device not in the config, 5 failed logins in 10 minutes, or 3 failed `sudo` passwords in a row.

**Why this is not lock-in:** the collector, Grafana Alloy, is open source and can send to a self-managed Grafana stack or other platforms [11]. The free plan keeps only 14 days in total, so M9 stores the long-term history in the owner's storage, and leaving Grafana Cloud loses none of it. The tradeoff is that anything older than 14 days is not in the dashboards; it has to be loaded from the archive first.

**Archive cost:** even at the free plan's full 50 GB of logs a month with no compression, 13 months is 650 GB, or about $4.50 a month at Backblaze's price [9]. Real use should be far lower.

**Free plan limits (Grafana Cloud [8]):** 10,000 metric series, 50 GB of logs a month, 14 days of retention, 3 users and 100,000 outside checks a month. Checking once a minute from one location covers 2 sites, and the others share what is left: a third site is checked every 5 minutes. Grafana's documentation mentions up to 500 alert rules on the free plan, but no page gives a limit for emails or says what happens to an account that nobody visits. That is why a second free service sends an email when Grafana's alerts themselves stop.

## 9. Performance and resources

| ID | Requirement |
|---|---|
| R1 | Every container has CPU, memory, process and log size limits |
| R2 | App memory limits may not add up to more than the server's memory minus 1 GB, which is kept for the system, Docker, Caddy and the collector |
| R3 | A small swap file absorbs short spikes; sustained use raises an alert |
| R4 | Unused images are removed weekly, except the releases kept for rollback |
| R5 | A load test with a reference app records what the smallest supported server can handle |
| R6 | A server with more apps than processors minus one gives a warning, never a refusal; databases, background jobs and A/B versions do not count as apps |

**Smallest supported server:** 2 vCPU, 4 GB memory, 40 GB disk, x86. **Recommended for several apps with databases:** 4 vCPU, 8 GB.

## 10. Backups and recovery

| ID | Requirement |
|---|---|
| B1 | Databases and app files are backed up every 20 minutes, so one failed run still meets the 1-hour limit |
| B2 | Backups are encrypted on the server and stored with a different provider |
| B3 | The server's storage key can only hide backups, never delete them for good. The storage deletes hidden files after 30 days, by a rule the server cannot change. So the server cleans up old copies itself, and an attack on them can be undone for 30 days |
| B4 | Retention: 24 hourly, 7 daily, 4 weekly and 12 monthly copies, so that a mistake noticed late can still be undone |
| B5 | A restore test runs automatically every month |
| B6 | A full rebuild on a new server is rehearsed before the first release, then every 3 months, and timed |

## 11. Budget

Prices were checked on 2026-12-28. Confirm them before ordering.

| Item | Monthly cost |
|---|---|
| Server | $5 to $18 |
| WireGuard, Caddy, Ansible | $0 |
| Cloudflare and Grafana Cloud free plans | $0 |
| Backup and log archive storage (Backblaze B2) | First 10 GB free, then $6.95 per TB [9] |
| GitHub Free with private repos | $0 within the included $12 of CI, about 2,000 Linux minutes; container image storage is currently free [12] |

The domain name is not included.

| Provider plan | Specs | Price | Notes |
|---|---|---|---|
| OVHcloud VPS-2 | 4 vCPU, 8 GB, 75 GB | from $8.50 | **First candidate.** Contract and tax terms not confirmed |
| OVHcloud VPS-1 | 2 vCPU, 4 GB, 40 GB | from $4.54 | Meets the minimum |
| netcup VPS 500 G12.5 | 2 vCPU, 4 GB, 64 GB | €9.50 with 19% VAT | 12-month term |
| Hetzner CPX22, Helsinki | 2 vCPU, 4 GB, 80 GB | $19.49 plus $0.60 for IPv4 | Over budget with IPv4; cheaper plans listed as sold out by a third-party tracker |
| DigitalOcean | 2 vCPU, 4 GB, 80 GB | $24 | Over budget |

OVHcloud lists Ubuntu 26.04 for its VPS line. Its firewall covers IPv4 only and allows any traffic that matches no rule, so the last rule must deny everything [18]. Before ordering from netcup, confirm both points; its plan page showed neither.

## 12. Phases

| Phase | Delivers | Done when |
|---|---|---|
| 0. Setup | New repo layout replacing the Python scaffold, CI with test virtual machines, secret blocking (S7, S8) in place before the first commit | An empty run passes in CI; a planted fake secret is blocked |
| 1. Hardened server | Sections 6 Access, Network (N1, N2) and Server; the encrypted config repo and offline key copy (S1, S3), because WireGuard keys are secrets; `verify` | A fresh server passes `verify` and an outside port scan |
| 2. Docker platform | Containers except C5 and C6, Caddy, HTTPS, app secrets, limits, a reference app | Two apps run and cannot reach each other; port 9999 test is blocked |
| 3. Deploys and backups | Sections 7 and 10, with A/B tests and staging; image signing and scanning (C5, C6), which need the CI pipeline | A bad release rolls back within 2 minutes; a rebuild takes under 1 hour; an A/B test runs on a staging copy, then for visitors |
| 4. Monitoring | Section 8; load test (R5); a trial of every secret replacement (S4) | Each alert has been triggered on purpose and received |
| 5. Later | Zero downtime, Debian 13 | Planned separately |

Version 1.0 is phases 0 to 4. No real user data goes on a server before it is finished: deploys, monitoring and the limits on resources (sections 7 to 9) matter as much as backups (decided by the owner on 2026-12-29).

## 13. Risks

| Risk | Response |
|---|---|
| The operator is locked out | A4 undoes the change; A6 gives another way in |
| dev-sec settings conflict with Docker (for example, IP forwarding) | Documented exceptions, tested in CI |
| Ubuntu 26.04 replaced `sudo` with `sudo-rs`, which broke Ansible password prompts [10] | Pin an Ansible version with the fix, tested in CI |
| Docker 29's default image storage does not work with `userns-remap` [19] | Select the older storage explicitly, tested at the start of phase 2 |
| One server is a single point of failure | Accepted by the owner; the rebuild is rehearsed and timed |
| Free plans or prices change | Nothing depends on a paid feature; review costs every 3 months |
| Signing images from private repos writes details to a public log | Use a signing key with public logging off; confirm in phase 3 |

## 14. Open questions

Nothing here blocks the implementation plan. These can wait until the server is set up, and the answers go in the private config repo, not in this document:

1. Which time zone does the 02:00 to 05:00 window use?
2. Which email address receives alerts?
3. Which provider? Section 11 lists a first candidate and what to confirm.

The $20 limit is treated as the total, including the server.

## 15. Left to the builder

Role and file layout, exact firewall rules, the backup tool (restic is the likely choice), how container metrics are collected without exposing the Docker socket, how the archive copy is made (Alloy's own S3 exporter is still marked experimental [14], so do not depend on it), the Compose template for apps, and command names other than `verify`.

## Sources

1. [Docker: packet filtering and firewalls](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
2. [dev-sec Ansible hardening collection](https://github.com/dev-sec/ansible-collection-hardening)
3. [Tailscale pricing](https://tailscale.com/pricing)
4. [Docker: rootless mode limitations](https://docs.docker.com/engine/security/rootless/troubleshoot/) and [userns-remap](https://docs.docker.com/engine/security/userns-remap/)
5. [Docker with nftables](https://docs.docker.com/engine/network/firewall-nftables/)
6. [Trivy security advisory](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23) and [Socket's analysis](https://socket.dev/blog/trivy-under-Attack-again-github-actions-compromise)
7. [GitHub: deployments and environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)
8. [Grafana Cloud pricing](https://grafana.com/pricing/)
9. [Backblaze B2 pricing](https://www.backblaze.com/cloud-storage/pricing)
10. [Ansible issue 85837](https://github.com/ansible/ansible/issues/85837)
11. [Grafana Alloy introduction](https://grafana.com/docs/alloy/latest/introduction/) and [source code](https://github.com/grafana/alloy)
12. [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) and [GitHub Packages billing](https://docs.github.com/en/billing/concepts/product-billing/github-packages)
13. [GitHub: setting repository visibility](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility)
14. [Grafana Alloy: S3 exporter](https://grafana.com/docs/alloy/latest/reference/components/otelcol/otelcol.exporter.awss3/)
15. [GitHub: reusing workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations)
16. [GitHub: container registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
17. [GitHub: protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
18. [OVHcloud: VPS systems](https://www.ovhcloud.com/en/vps/os/) and [network firewall](https://docs.ovhcloud.com/en/guides/bare-metal-cloud/dedicated-servers/firewall-network)
19. [Docker: containerd image store](https://docs.docker.com/engine/storage/containerd/)

Server prices: [OVHcloud](https://www.ovhcloud.com/en/vps/), [netcup](https://www.netcup.com/en/server/vps), [Hetzner via StackRates](https://stackrates.ai/hosting/hetzner/), [DigitalOcean](https://www.digitalocean.com/pricing/droplets). Port binding defaults: [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/).
