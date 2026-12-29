# vps-builder

[![check](https://github.com/ElielVSAlmeida/vps-builder/actions/workflows/check.yml/badge.svg)](https://github.com/ElielVSAlmeida/vps-builder/actions/workflows/check.yml)

**Turns a freshly rented Ubuntu 26.04 server into a hardened host for your Docker apps with one command, and proves from outside that it worked.**

Most hardening guides stop before Docker, and Docker then undoes part of their work: a port that a container publishes [goes around the `ufw` firewall](https://docs.docker.com/engine/network/packet-filtering-firewalls/). vps-builder sets up both together. It is made for people who rent a server and want to host public websites on it safely, without being a full-time system administrator.

> [!WARNING]
> **Not ready for real user data yet.** It has only been tried on virtual machines, not at a hosting provider, with Let's Encrypt, with Cloudflare, with Backblaze, with a real release on GitHub, with Grafana Cloud or with Healthchecks.io. See [Status](#status).

## What you get

- **A server that only you can log in to.** SSH answers only through your own WireGuard tunnel, and only to keys. Before public SSH is closed, the run proves that you can still log in. If you cannot, it opens again by itself.
- **Apps that cannot harm each other.** Each has its own network, databases, secrets, and limits on memory and processor time. None can reach your devices, and root inside a container is not root on the server.
- **HTTPS without work.** Caddy gets and renews the certificates. If you use Cloudflare, visitors who try to go around it are refused.
- **Databases in one line.** PostgreSQL, Redis and ClickHouse are ready to use, and so are background jobs. Another kind of database is one new folder.
- **New versions by themselves.** Push to `main`, and GitHub tests, scans and signs your app. The server fetches it, checks your signature and makes a backup first. If the new version is not healthy, the old one stays. A/B tests and a private staging copy are part of it.
- **Backups you can trust.** Every 20 minutes, encrypted on the server, at another company. The key on the server cannot delete them for good, and once a month the server loads the newest copies to prove that they work.
- **An email when something is wrong,** such as a website that is down, a full disk, a late backup or a strange login. Dashboards show how each app and server is doing, and logs are kept for 13 months. This uses free accounts at Grafana Cloud and Healthchecks.io.
- **Security updates at night,** with a restart only when one is needed.
- **A check for every rule.** One command tests the server and scans it from outside, on IPv4 and IPv6. A check that could not run counts as failed.

## How it works

```mermaid
flowchart LR
    you["Your computer"]
    visitors["Visitors"]
    subgraph server["Your server"]
        caddy["Caddy"]
        subgraph blog["App: blog"]
            blog_web["website"] --> blog_db[("PostgreSQL")]
        end
        subgraph shop["App: shop"]
            shop_web["website"] --> shop_db[("Redis")]
        end
    end
    storage[("Encrypted backups<br/>at another company")]

    you -- "SSH through WireGuard" --> server
    visitors -- "HTTPS" --> caddy
    caddy --> blog_web
    caddy --> shop_web
    server -- "every 20 minutes" --> storage
```

You work with two folders. This one is the tool and holds nothing about you. The other one, `my-servers`, is your own private repo with your server's address, the people who may log in, your apps and your encrypted secrets.

An app is one small file there:

```yaml
# my-servers/apps/web1/blog.yml
image: ghcr.io/YOU/blog:1.0.0@sha256:...
domains: [blog.example.com]
port: 8080
health: /healthz
user: 1000
memory: 256m
cpus: 0.5
processes: 100
needs: {postgres: {memory: 512m}}
```

Its passwords go in a second file next to it, `blog.sops.yml`, which you encrypt.

Five commands do the work. All of them run on your computer and never change its settings:

| Command | What it does |
|---|---|
| `bin/apply ../my-servers` | Sets up the server, or brings it back in line with your files. Safe to repeat |
| `bin/verify ../my-servers` | Checks every rule on the server and scans it from outside |
| `bin/restore ../my-servers web1 blog` | Brings the data of an app back from a backup |
| `bin/rollback ../my-servers web1 blog` | Starts the version of an app that ran before this one |
| `bin/archive ../my-servers web1 2027-01-15` | Fetches the logs of one day, up to 13 months back |

An app file that is unsafe or incomplete is refused before anything on the server changes.

## Get started

You need a server with a fresh Ubuntu 26.04, at least 2 processors and 4 GB of memory, a domain, and about an hour the first time.

1. [Set up a clone](#set-up-a-clone) of this repo.
2. Follow [docs/setup.md](docs/setup.md) to set up the server.
3. Follow [docs/app-guide.md](docs/app-guide.md) to make your app fit the server, whether it is new or exists already.

## Set up a clone

You need Linux on x86-64, [uv](https://docs.astral.sh/uv/) and Git.

1. Get the code:

   ```sh
   git clone https://github.com/ElielVSAlmeida/vps-builder.git
   cd vps-builder
   ```

2. Install Ansible and its collections into `.venv/` and `collections/`:

   ```sh
   uv sync --locked
   uv run --locked ansible-galaxy collection install --no-deps -r requirements.yml
   ```

3. Install the secret scanner, SOPS and age into `.tools/`. It stops if a download does not match its expected checksum:

   ```sh
   tools/install
   ```

The next two steps are only for changing this repo.

4. Turn on the commit check. Git does not do this for you when you clone:

   ```sh
   git config core.hooksPath .githooks
   ```

5. Use your GitHub no-reply address for commits here (GitHub, Settings, Emails):

   ```sh
   git config user.email "ID+USERNAME@users.noreply.github.com"
   ```

### What the commit check blocks

Passwords, keys and tokens, even encrypted ones; public IP addresses; and personal email addresses. It checks files, commit messages and the commit author.

It cannot recognise your real domains and server names by itself. Put them in a text file outside this repo, one per line, and point to it:

```sh
git config vpsbuilder.privateNames ~/path/to/private-names.txt
```

## How it is tested

The tests start two real virtual machines: one is the server, the other plays the internet. More than 100 tests then install everything on an empty Ubuntu, restart it, and check it from outside. They also break one setting after another on purpose, to prove that `bin/verify` notices, and rebuild a lost server from its backups.

```sh
uv run --locked pytest tests/repo    # the files of this repo, about a minute
tests/vm/start                       # needs QEMU and KVM, and 5 GB of free memory
uv run --locked pytest tests/vm      # the server itself, a few hours
tests/vm/stop
```

## Status

| Part | State |
|---|---|
| Hardened server | Done |
| Apps, databases and HTTPS | Done |
| Backups and restore | Done |
| Automatic deploys from GitHub, A/B tests, staging | Done |
| Monitoring, alerts by email, load test | Done |

Version 1.0 is all of these. **Done** means that it passes its tests on virtual machines.

**What it does not do:** it runs on one server, so there is no second one that takes over. It supports only Ubuntu 26.04. It cannot fix mistakes inside your app; the app guide has a checklist for those. And it comes without any warranty, as the licence says.

## Documentation

| For | Read |
|---|---|
| Setting up a server, restoring data, replacing keys | [docs/setup.md](docs/setup.md) |
| Building or adapting an app | [docs/app-guide.md](docs/app-guide.md) |
| Releasing apps from GitHub | [deploy-workflow](deploy-workflow/README.md) |
| Offering apps another database or service | [roles/apps/adaptors](roles/apps/adaptors/README.md) |
| Every requirement, decision and risk | [docs/PRD.md](docs/PRD.md) |

## Licence

[MIT](LICENSE)
