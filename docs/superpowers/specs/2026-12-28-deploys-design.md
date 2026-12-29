# Design: Deploys (phase 3, second half)

Status: **draft, not approved** · 2026-12-28 · to be built after [backups](2026-12-28-backups-design.md) · the risky parts are tried, see "Tried on the test server"

Covers P1 to P7, C5, C6, S5 and S6 of [the PRD](../../PRD.md), and follows its decisions D9 (the server fetches the release itself), D11 (the shared workflow lives in a small public repo) and D12 (a second GitHub account that can only read images).

## Intent

Pushing to `main` in an app's repo puts the new version on the server within a few minutes, without anyone logging in. A bad version takes itself back within two minutes. Whoever steals GitHub's secrets cannot log in to the server, and a broken-into app repo cannot release another app.

**Not in this half:** a staging server, approving by hand, two versions running side by side, alerts (phase 4).

**It has failed if** an image without a valid signature runs, an old release can be replayed, a failed deploy leaves the app down, or `bin/apply` puts an older version back.

## What the operator does

1. Once: creates the public repo for the shared workflow. The second GitHub account, with its token that can only read images, exists since phase 2 (S10).
2. Per app: runs one command that makes a signing key. The private half goes in the app repo's GitHub secrets, the public half in the app's file in `my-servers`.
3. Per app: adds a workflow of a few lines to the app's repo that calls the shared one.
4. In the app's file, replaces the fixed `image` with the name to follow. An app with a fixed `image` keeps working as today.

To go back by hand: `bin/rollback ../my-servers web1 blog`.

## How it works

### In GitHub (P1, C6, S5, S6)

The shared workflow tests, builds, scans, publishes and signs, in that order. A critical flaw that has a fix stops it. Everything it uses is pinned, and pull requests from forks only get the tests.

The signature covers the image's digest, the app's name and a release number that only goes up.

### On the server (P2, P4, P6, P7, C5)

Every minute a timer asks the registry which digest the app's `release` tag points to. For a new one it:

1. checks the signature with that app's own public key, and that the name fits and the number is higher than the last one. Otherwise it stops and keeps the current version;
2. downloads the image;
3. makes a backup. If that fails, there is no deploy;
4. starts the new version of the website and its workers. That takes about two seconds, and the web server lets visitors wait that long instead of showing them an error;
5. asks the health address for up to 60 seconds. If there is no good answer, it starts the previous version again and never tries this release a second time;
6. writes down the commit, digest, time and result.

GitHub publishes no limit for its image registry, only that it may slow down excessive use. So the server asks for the digest alone, which is the smallest question there is, one app after the other. If the registry says "too many requests", it waits longer each time, and the running version is not affected.

The rules for the container come from `my-servers` and never from the image, so a release cannot give itself more rights (C4).

### Who decides which version runs

The server keeps the current digest in a file of its own. `bin/apply` creates that file for a new app and never changes it afterwards. Without this, the next `bin/apply` would bring back an old version.

### Going back (P5)

The last three releases stay on the server. After a rollback the server stays on that version until a newer release arrives.

**The database does not go back with it.** Changes to tables have to work with the previous version too (P6). The app guide gets a part on how to do that in two steps.

## Approaches considered

**Proving that an image is ours**

- **A signing key per app, nothing in a public log (chosen).** Private repos stay private, and one stolen key affects one app. The key has to be replaced by hand if it leaks.
- **Signatures tied to the GitHub identity, without keys.** Nothing to steal, but by default it writes the names of repos to a public log.

**Telling the server which release to run**

- **A tag that moves, checked by signature and number (chosen).** Works with any registry and needs no other service.
- **A commit in `my-servers` for each release.** A nice history, but the server would need access to the repo with all secrets.

**Scanner**

- **Grype, a pinned program (chosen).** The Trivy Action was hijacked in March 2026, as the PRD notes.
- **Trivy, also as a pinned program.** Would be fine too; the attack was on its GitHub Action.

## Proof

A registry on the second test machine takes signed, unsigned, replayed and broken releases. The tests prove that only the right one runs, that a broken one is taken back within two minutes, and that `bin/apply` does not change the version. The shared workflow itself can only be tried on GitHub.

## Tried on the test server

Done on 2026-12-28 with cosign 3.1.7 and a private registry on the test server:

- [x] **Signing and checking need no online service.** Both work with the internet blocked, so nothing can end up in a public log. For signing, cosign gets a settings file that lists no services.
- [x] **Only the right release is accepted.** Refused: no signature, another key, another app's name, another release number. The number can be read from a checked signature, so the server can compare it with the last one.
- [x] **Replacing a container takes 2.2 seconds.** Visitors got errors for that time. With two more settings in the web server, 208 visits during a replacement all succeeded, and the slowest took 2.6 seconds.
- [x] **Asking GitHub's registry every minute, for every app:** GitHub publishes no limit, so this could not be settled. The server copes with being told to wait.

Not tried: the shared workflow on GitHub.

## Risks

- **The classic token of the second account** can read every image that account was given. It never gets write access.
- **A release that is healthy but wrong** is not taken back by itself. That is what `bin/rollback` is for.
- **Changing the signing key** needs the new public half on the server before the first release that uses it.
