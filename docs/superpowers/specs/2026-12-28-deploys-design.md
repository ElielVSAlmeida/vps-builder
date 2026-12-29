# Design: Deploys (phase 3, second half)

Status: **approved on 2026-12-29,** including A/B tests and staging · to be built after [backups](2026-12-28-backups-design.md) · the risky parts are tried, see "Tried on the test server"

Covers P1 to P9, C5, C6, S5 and S6 of [the PRD](../../PRD.md), and follows its decisions D9 (the server fetches the release itself), D11 (the shared workflow lives in a small public repo) and D12 (a second GitHub account that can only read images).

## Intent

Pushing to `main` in an app's repo puts the new version on the server within a few minutes, without anyone logging in. A bad version takes itself back within two minutes. Whoever steals GitHub's secrets cannot log in to the server, and a broken-into app repo cannot release another app.

An app can also run in two versions at once, so that the owner can measure which one visitors like better, and every version can be tried on a private copy first.

**Not in this half:** alerts (phase 4), and reading the results of an A/B test, which is the app's work.

**It has failed if** an image without a valid signature runs, an old release can be replayed, a failed deploy leaves the app down, `bin/apply` puts an older version back, or a visitor changes version in the middle of a test.

## What the operator does

1. Once: creates the public repo for the shared workflow. The second GitHub account, with its token that can only read images, exists since phase 2 (S10).
2. Per app: runs one command that makes a signing key. The private half goes in the app repo's GitHub secrets, the public half in the app's file in `my-servers`.
3. Per app: adds a workflow of a few lines to the app's repo that calls the shared one.
4. In the app's file, replaces the fixed `image` with the name to follow. An app with a fixed `image` keeps working as today.

To go back by hand: `bin/rollback ../my-servers web1 blog`.

## How it works

### In GitHub (P1, C6, S5, S6)

The shared workflow tests, builds, scans, publishes and signs, in that order. A critical flaw that has a fix stops it. Everything it uses is pinned. A pull request is tested, built and scanned, but gets no secret and publishes nothing.

Signing is a job of its own, on another machine than the tests and the build. Those run code of everyone the app depends on, and the key that decides what the server runs is never near it.

The signature covers the image's digest, the app's name, the tag it was made for and a release number that only goes up. The number is the time of signing. With the tag in it, an image that was only signed for `staging` cannot be passed off as a release.

### On the server (P2, P4, P6, P7, C5)

Every minute a timer asks the registry which digest the app's tag points to. The tag is called `release` unless the app file names another one. For a new digest it:

1. checks the signature with that app's own public key, and that the name and tag fit and the number is higher than the last one. Otherwise it stops and keeps the current version;
2. downloads the image;
3. makes a backup. If that fails, there is no deploy;
4. starts the new version of the website and its workers. That takes about two seconds, and the web server lets visitors wait that long instead of showing them an error. It only tries again while nothing answers. A request that the old version already had is not sent twice, because one that crashes the app would then do so again and again;
5. asks the health address for up to 60 seconds. If there is no good answer, it starts the previous version again and never tries this release a second time;
6. writes down the commit, digest, time and result.

GitHub publishes no limit for its image registry, only that it may slow down excessive use. So the server asks for the digest alone, which is the smallest question there is, one app after the other. If the registry says "too many requests", it waits longer each time, and the running version is not affected.

The rules for the container come from `my-servers` and never from the image, so a release cannot give itself more rights (C4).

### Who decides which version runs

The server keeps the current digest in a file of its own. `bin/apply` chooses the first version of a new app and never changes one that was healthy once. Without this, the next `bin/apply` would bring back an old version.

- **A first version that does not work** makes room: publish a fixed one and run `bin/apply` again.
- **A tag or app that is no longer followed** is forgotten, except for its last number. If an A/B test or a staging copy comes back months later, it starts with the newest release.
- **An app of which one version has no release yet** gets no deploys until `bin/apply` went through, because Docker needs an image for each version.

### Going back (P5)

The last three releases stay on the server. After a rollback the server stays on that version until a newer release arrives.

**The database does not go back with it.** Changes to tables have to work with the previous version too (P6). The app guide gets a part on how to do that in two steps.

## A/B tests (P8)

The server runs the versions, splits the visitors and tells the app which version it is. The app writes that down with every event, for example in its ClickHouse, and the owner reads the results there.

### On one server: two containers

One block in the app's file:

```yaml
ab_test:
  name: checkout
  versions:
    - {name: a, share: 80}
    - name: b
      share: 20
      follow: release-b                  # another image; leave it out to use the same one
      environment: {CHECKOUT: one-page}  # another setting; leave it out if the image differs
```

- **Each version is a container of its own**, under the same rules, with the same databases, files and secrets. So each one needs the app's memory again, and the check on the server's total memory counts it.
- **New visitors are drawn at random.** A cookie then keeps them on their version for 30 days. It holds only the letter of the version, and its name contains the name of the test, so a new test draws everyone again.
- **The app gets two variables,** `AB_TEST=checkout` and `AB_VERSION=b`.
- **Workers run the first version in the list only.** A job that has to know the visitor's version gets it from the app, as part of the job.
- **Each version has its own releases.** Version b follows its own tag, which a branch in the app's repo publishes, and is taken back by itself if it is not healthy. Versions that follow the same tag are replaced together, and go back together. By hand: `bin/rollback ../my-servers web1 blog b`.
- **If b stops working,** its visitors see a until it is back. The app still records the version that really answered. Visitors of a are never sent to b, because b is the experiment.
- **To end the test,** merge the winner and remove the block.

Refused before anything changes: shares that do not add up to 100, a version or test name that does not fit in a cookie or container name, and the same version twice.

### Server by server: one version per country

Each server has its own app files in `my-servers`, so the same block says it. In Brazil:

```yaml
ab_test:
  name: checkout
  versions:
    - {name: b, share: 100, follow: release-b}
```

In Germany the list has only `{name: a, share: 100}`. No cookie is needed, and only one container runs. Each server has its own ClickHouse, and the owner compares the results by hand.

**Compare countries with care.** Brazil on b against Germany on a mixes the effect of the version with the effect of the country. Splitting the visitors inside each country, with the first way on both servers, gives an answer per country that can be trusted.

### What the app has to do

A new part of the app guide, with a block for coding agents:

- save `AB_TEST` and `AB_VERSION` with every event, and give each visitor an ID of its own, because the version alone does not tell how many people there were;
- keep changes to tables working with every version that runs, not only with the previous one;
- put a fingerprint in the names of scripts and styles, such as `app.4f1b.js`. Cloudflare keeps one copy per name, so visitors of b could get the script of a otherwise;
- a person with two devices may see both versions. If that matters, the app has to choose by account, inside its own code;
- in the EU, the cookie and the measuring may need the visitor's consent. The owner has to find that out for each app.

## Staging (P9)

Staging is a private copy of the app, to try a version or a whole A/B test before visitors see it. It is a normal app file with its own name, address and databases, on the same server or on another one:

```yaml
# apps/web1/blog-staging.yml, next to blog.yml
release: {app: blog, follow: staging}   # accepts what is signed for blog, for this tag
domains: [staging.blog.example.com]
login: {user: owner}                    # the password's hash is a secret, as everywhere else
```

- **Nothing is shared with the real app:** other databases, files and passwords, and the two cannot reach each other (C1). So real user data has no reason to be there.
- **A login stands in front of it.** The web server asks for it and does not pass it on to the app. Programs that send their own `Authorization` header, such as a phone app, cannot get past it, so leave `login` out for those.
- **Trying an A/B test:** the same `ab_test` block works here. On an app with a login, the addresses `/.ab/a` and `/.ab/b` choose a version, so the owner can look at each one without waiting for luck. The real site does not have these addresses.
- **Promoting:** with staging, a push to `main` publishes for `staging`. When it is good, the owner starts **promote** in the app repo's GitHub Actions and names the commit that was tried. That signs the same image for `release`, without building it again, so what was tried is what goes live. If `staging` points to another commit by then, it stops. This is also the approval by hand. An app without staging releases straight from `main`.

A staging copy takes as much memory as the app. To save it, delete the file and run `bin/apply` when it is not needed. Its data stays until the owner removes it, as with every app.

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

**Splitting the visitors**

- **Our own few rules in Caddy (chosen).** A real random draw, a cookie that can be read, and b's visitors go to a when b is down.
- **Caddy's ready-made cookie option.** Shorter, but new visitors go in a fixed order (four to a, one to b, and so on), and the cookie holds a code that says nothing.
- **Inside the app, with a feature flag.** Can choose by account, but every app has to build it, and it cannot compare two images. An app may still do this; the server is not in the way.

**Staging**

- **A second app file (chosen).** Everything that keeps apps apart already works for it.
- **A hidden version of the real app.** Less memory, but it would use the real databases.

## Proof

A registry on the second test machine takes signed, unsigned, replayed and broken releases. The tests prove that only the right one runs, that a broken one is taken back within two minutes, and that `bin/apply` does not change the version.

For A/B tests, visitors from the second machine prove the split, that returning visitors keep their version, that the app is told the right version, that b's visitors see a while b is down, and that a broken release of b leaves a alone. For staging, they prove that nobody gets in without the login, that an image signed only for `staging` is refused by the real app, and that promoting keeps the digest.

The shared workflow itself can only be tried on GitHub.

## Tried on the test server

Done on 2026-12-28 with cosign 3.1.7 and a private registry on the test server:

- [x] **Signing and checking need no online service.** Both work with the internet blocked, so nothing can end up in a public log. For signing, cosign gets a settings file that lists no services.
- [x] **Only the right release is accepted.** Refused: no signature, another key, another app's name, another release number. The number can be read from a checked signature, so the server can compare it with the last one.
- [x] **Replacing a container takes 2.2 seconds.** Visitors got errors for that time. With two more settings in the web server, 208 visits during a replacement all succeeded, and the slowest took 2.6 seconds.
- [x] **Asking GitHub's registry every minute, for every app:** GitHub publishes no limit, so this could not be settled. The server copes with being told to wait.

Done on 2026-12-29 with the web server alone, and two stand-ins for the versions:

- [x] **The split is right and random.** With 20% for b, 411 of 2,000 new visitors got it. The share moves in steps of 0.4%.
- [x] **Returning visitors keep their version** in 100 of 100 visits. A cookie of an older test, or with nonsense in it, leads to a new draw.
- [x] **When b stops,** its visitors got a without an error in 20 of 20 visits, and b again 11 seconds after it was back.
- [x] **When a is replaced,** 40 of 40 visitors waited and got an answer.
- [x] **The login** lets nobody in without a password or with a wrong one, and the addresses that choose a version are behind it too.

Not tried: the shared workflow on GitHub, the tag inside the signature, and an A/B test with real containers and databases.

## Risks

- **The classic token of the second account** can read every image that account was given. It never gets write access.
- **A release that is healthy but wrong** is not taken back by itself. That is what `bin/rollback` is for.
- **Changing the signing key** needs the new public half on the server before the first release that uses it.
- **Both versions of an A/B test write to the same databases.** A bug in b can damage data that a uses. The backup before each deploy is the way back.
- **Changing the shares in the middle of a test** moves nobody who already has a version, so the groups no longer match the shares. Start a test with a new name instead.
