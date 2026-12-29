# Release an app to your server

Workflows that several app repos share. They test, build, scan, publish and sign an app, and the server then fetches the new version by itself. Nothing here is secret, and nothing here can log in to a server.

This folder is made in the `vps-builder` repo, where its tests are. Change it there, not in a copy.

## Set it up once

Put the contents of this folder into a public repo of its own, such as `YOU/deploy-workflow`. It has to be public if one of your apps is, because a public repo cannot use a workflow from a private one.

## For each app

1. **Make its signing key** on your computer. Whoever has this key decides what the server runs, so every app gets its own:

   ```sh
   (umask 077 && openssl ecparam -name prime256v1 -genkey -noout -out blog.key)
   openssl ec -in blog.key -pubout
   ```

   The second command prints the public half. It goes into the app's file in `my-servers`, under `release`.

2. **Store the private half** in the app's repo on GitHub: **Settings → Secrets and variables → Actions → New repository secret**, with the name `SIGNING_KEY` and the whole content of `blog.key`. Then delete `blog.key`. If you ever need it again, make a new pair.

3. **Add the workflow** to the app's repo, as `.github/workflows/release.yml`. Replace `COMMIT` with the full commit ID of this repo that you want to use, so that nobody can change it behind your back:

   ```yaml
   name: release

   on:
     push:
       branches: [main]
     pull_request:

   permissions:
     contents: read
     packages: write

   # One after the other, so that an older version never finishes last.
   concurrency:
     group: release-${{ github.ref }}

   jobs:
     release:
       uses: YOU/deploy-workflow/.github/workflows/release.yml@COMMIT
       with:
         app: blog
         test: npm ci && npm test
       secrets:
         signing_key: ${{ secrets.SIGNING_KEY }}
   ```

Every push to `main` is now a release. A pull request is tested, built and scanned, but never published, and gets no secret.

**Protect `main`.** Whoever can push to it can release. In the repo's settings, ask for a pull request before anything reaches `main`, and use a passkey or an app for your GitHub login.

If you uploaded the image by hand before, the repo may not be allowed to replace it: open the package on GitHub, then **Package settings → Manage Actions access**, and give the repo the role **Write**.

## When the scan stops a release

The scan looks for critical flaws that an update would fix. Update what its table names. Often a newer base image is enough.

If a flaw does not concern your app, write down why in a file `.grype.yaml` in the app's repo:

```yaml
ignore:
  - vulnerability: CVE-2026-0000
    reason: we never open files that visitors send
```

## Staging, and a second version

The input `tag` says what a release is for. The server refuses an image under any other tag than the one it was signed for.

- **Staging:** add `tag: staging`. Every push to `main` then goes to the private copy only.
- **Version b of an A/B test:** a second workflow that starts on another branch, with `tag: release-b`.

To put on the real app exactly what runs on staging, add `.github/workflows/promote.yml` to the app's repo, and start it by hand under **Actions → promote → Run workflow**:

```yaml
name: promote

on:
  workflow_dispatch:
    inputs:
      commit:
        description: The commit that you tried on staging
        required: true

permissions:
  contents: read
  packages: write

concurrency:
  group: promote

jobs:
  promote:
    uses: YOU/deploy-workflow/.github/workflows/promote.yml@COMMIT
    with:
      app: blog
      commit: ${{ inputs.commit }}
    secrets:
      signing_key: ${{ secrets.SIGNING_KEY }}
```

It asks for the commit that you tried. `sudo vps-deploy list` on the server shows which one staging runs. If `staging` has moved on since, for example because of another push to `main`, the workflow stops and nothing goes live.
