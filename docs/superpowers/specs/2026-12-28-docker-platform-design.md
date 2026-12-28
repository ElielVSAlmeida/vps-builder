# Design: Docker platform (phase 2)

Status: approved by the owner · 2026-12-28, with the adaptors, workers and app guide they asked for

Covers N3 to N8, C1 to C4, S2, W1, W2, R1 to R4 and the Docker part of H2 of [the PRD](../../PRD.md).

## Intent

A hardened server runs several web apps behind Caddy with HTTPS. Adding an app means adding one file to the config repo and running `bin/apply`. An app that is broken into cannot reach the other apps, the server's own services, or the operator's computer.

**Not in this phase:** automatic deploys, private images, signing and scanning (C5, C6), backups, monitoring. No real user data before phase 3.

**It has failed if** one app can reach another, a container port is public by accident, or an unsafe app is started instead of refused.

## What the operator does

1. Writes one file per app, for example `apps/web1/blog.yml` in `my-servers`:

   ```yaml
   image: ghcr.io/example/blog@sha256:…   # by digest; a tag alone is refused
   domains: [blog.example.com]
   port: 8080            # the port the app listens on inside its container
   user: 1000            # never 0
   memory: 256m
   cpus: 0.5
   processes: 100
   writable: [/data]     # everything else is read-only
   health: /healthz      # answers 200 when the app is ready
   secrets: [mail_password]
   needs:                # adaptors, each private to this app
     postgres: {memory: 512m}
     redis: {memory: 128m}
     clickhouse: {memory: 1g}
   workers:              # background jobs: same image, another command
     mailer: {command: [node, mailer.js], memory: 128m, cpus: 0.25, processes: 50}
   ```

2. Puts the secret values in `apps/web1/blog.sops.yml`, encrypted like the server's own secrets. Each adaptor needs a password there, such as `postgres_password`.
3. Points the domain at the server and runs `bin/apply`, then `bin/verify`.

Taking an app out of the config stops it and removes its containers. Its data stays in `/srv/apps/<name>` until someone deletes it by hand.

## How it works

### Docker (C1, C2, N3, R1, H2)

- Installed from Docker's own package source. The settings file is written **before** the package, so no container ever exists without `userns-remap`.
- The user range is fixed (1000000 to 1065535). Docker would otherwise pick one per server, and files restored on a new server could belong to the wrong user.
- Settings: older image storage (`overlay2`), ports on `127.0.0.1` for both kinds of network, log size caps, `no-new-privileges`, and `live-restore`, so apps keep running while Docker restarts.
- Upgrades install by themselves from 02:00, but only within version 29 (approved by the owner).

### Firewall (N4, N5, N7)

The rules go in the `DOCKER-USER` chain and load with ufw's own files, for IPv4 and IPv6. For traffic to containers, only public ports 80 and 443 pass.

**New rule (N8):** containers cannot open connections to private addresses outside Docker. Without it, a test app reached the operator's laptop through the WireGuard tunnel. The same rule covers the metadata address (N7) and a provider's private network.

### Apps (C3, C4, N6, S2, R1, R2)

- Each app is its own Compose project, written from one template. The template always sets a non-root user, no Linux capabilities, a read-only filesystem, and limits for memory, CPU, processes and logs.
- The app file has no words for "privileged", "host network" or "mount the Docker socket". An unknown word, a missing limit, user 0, or an image without a digest stops the run before anything on the server changes. The message names the app, the setting and the value (never a secret's value).
- The run also stops if all memory limits together exceed the server's memory minus 1 GB (R2).
- Secrets are files in `/run/secrets/`, readable only by the container that lists them. **The app has to read a file:** secrets are not offered as environment variables, because those show up in `docker inspect`. The guide has a small start script for existing apps that only read variables.

### Adaptors (N6)

PostgreSQL, Redis and ClickHouse come first; more will follow. Each one is a folder with one description file: image, port, user, where its data lives, how to tell that it is ready, and any config files it needs. The rest of the project never names a particular adaptor, so **a new one is a new folder and nothing else**.

- An adaptor belongs to one app. It sits on a network with no way out, shared only with that app and its workers.
- The app reaches it by its name, such as `postgres:5432`, as user `app`, with the password from `/run/secrets/postgres_password`.
- The same tests run on every folder: strict container rules, refusing a wrong password, keeping data after a restart, and starting within its smallest allowed memory.

### Workers

A worker runs the app's own image with another command, under the same rules, and Caddy does not send it visitors. Jobs that run on a schedule belong in a worker that keeps the schedule.

### Guide for app developers

`docs/app-guide.md` tells a developer, or a coding agent in the app's repo, how to build a container that fits: for a new app, and for an existing one that expects environment variables, root or a writable disk. It comes with a small example app and a Compose file that applies the server's rules on a developer's computer, so problems show up before `bin/apply`. The tests build and run that example.

### Caddy (D7, W1, W2)

- The official image, as non-root and read-only, with one capability: opening ports 80 and 443. It never sees the Docker socket.
- It joins a separate network per app. Adding an app interrupts all sites for about a second; other changes reload without interruption.
- Certificates come from Let's Encrypt in both modes and renew by themselves.
- Default headers, a 10 MB request limit and timeouts. An app file can change the size limit and timeouts.

### Cloudflare or direct (N5, D8)

One setting per server: `web_mode: cloudflare` (default) or `direct`. In Cloudflare mode:

- the firewall accepts 80 and 443 only from Cloudflare's published addresses;
- Caddy also asks for a certificate that only the owner's Cloudflare zone holds, because all Cloudflare customers share those addresses.

The operator creates that certificate and uploads it to Cloudflare; the guide will have the steps. If it expires, every site goes down, so `verify` fails 30 days before. It also fails when Cloudflare's published addresses differ from ours.

### Housekeeping (R3, R4)

A 1 GB swap file, and a weekly timer that removes unused images.

## Approaches considered

**Describing an app**

- **One small file in our own words (chosen).** Unsafe settings cannot be written down, so there is little to check. An app that needs something new means a change to the template.
- **The app's own `compose.yml`, checked before each start.** Any app fits, but we would maintain a security checker for all of Compose, and one missed option is a hole.

**Adaptors**

- **One database of each kind per app (chosen).** Uses more memory, but apps stay fully separate, also when one is broken into, restored or removed.
- **One shared PostgreSQL, Redis and ClickHouse.** Saves memory, but one hacked or overloaded app affects the others.

**Certificates behind Cloudflare**

- **Let's Encrypt over port 80 (chosen).** The same in both modes, and nothing secret to store.
- **Let's Encrypt over DNS.** Needs our own Caddy image and keeps a token on the server that can change DNS.
- **Cloudflare's 15-year origin certificate.** Simple, but works only behind Cloudflare and has to be replaced by hand.

**Docker upgrades (H2)**

- **Automatic within version 29 (chosen).** Security fixes arrive at night without the operator. It departs from the rule to pin exact versions, and a bad release could land while nobody watches.
- **Exact version, raised in this repo.** Every version is tested first, but a server nobody updates stays vulnerable.

## Proof

`verify` gets one test per ID. For N4 it starts a short-lived container on public port 9999, scans it from the operator's computer and removes it.

The test machines run two example apps, one with a database. They prove that the apps cannot reach each other or the laptop, that a bad app is refused, that a restart brings everything back, and that a second run reports `changed=0`. A small certificate authority on the second machine stands in for Let's Encrypt and Cloudflare.

**Needs a real domain:** Let's Encrypt itself, and Cloudflare in front. These go on the checklist, and the tests do not claim them.

**Not confirmed yet:** timeouts per app. Caddy marks that option as experimental, so the first test decides whether apps get it or share one setting.

## Already tried

On throwaway machines, 2026-12-28, with Docker 29.10.x, Compose 5.8.1 and Caddy 2.11.9, on a server hardened by phase 1:

| Test | Result |
|---|---|
| `userns-remap` | Works; Docker switches to `overlay2` for it |
| Port opened on all addresses on purpose, seen from outside | Open without our rule; closed with it, also after restarting Docker and the server |
| App to other app, to the server's SSH | Blocked |
| App to the operator's laptop through the tunnel | **Reached**; blocked with the new rule, internet and name lookups still work |
| Database to the internet | Blocked, name lookups too |
| Visitor addresses in Caddy | Real ones, IPv4 and IPv6 |
| HTTPS from a test certificate authority | Obtained automatically, HTTP redirects |
| Site that needs the Cloudflare certificate | Refused without it, answers with it |
| Phase 1's `verify` with Docker installed | Only the list of open ports (H3) has to change |

## Risks

- **The older image storage is on its way out.** Docker's new default does not work with `userns-remap`, and the [issue](https://github.com/moby/moby/issues/47377) is still open. If Docker drops the old one first, D5 has to be decided again. Staying within version 29 keeps that from happening overnight.
- **dev-sec turns IP forwarding off** at every run, which would cut off all containers. It becomes a written exception.
- **Docker Hub limits downloads,** which could make CI fail at random. The images are kept in the test machines' saved state.

## Left to the builder

Role names, file layout on the server, exact headers and timeouts, the example app images, and the wording of messages.
