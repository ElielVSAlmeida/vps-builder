# vps-builder

Turns a fresh Ubuntu 26.04 VPS into a hardened host that runs several Docker apps behind Caddy. It is built with Ansible and runs from your computer over SSH.

**Status:** early setup. It cannot configure a server yet. See [docs/PRD.md](docs/PRD.md) for the requirements and phases.

## Set up a clone

You need Linux on x86-64, [uv](https://docs.astral.sh/uv/) and Git.

1. Install the pinned tools into `.venv/`:

   ```sh
   uv sync --locked
   ```

2. Install the secret scanner into `.tools/`. The second command must print `OK`:

   ```sh
   curl -fsSLO https://github.com/betterleaks/betterleaks/releases/download/v2.0.3/betterleaks_2.0.3_linux_x64.tar.gz
   echo "08300905d9c526a19712779ba05084a734ed9fdcc633da72a8ec4a708a6ba2ac  betterleaks_2.0.3_linux_x64.tar.gz" | sha256sum --check
   mkdir -p .tools && tar -xzf betterleaks_2.0.3_linux_x64.tar.gz -C .tools betterleaks
   rm betterleaks_2.0.3_linux_x64.tar.gz
   ```

3. Turn on the commit check. Git does not do this for you when you clone:

   ```sh
   git config core.hooksPath .githooks
   ```

4. Use your GitHub no-reply address for commits here (GitHub, Settings, Emails):

   ```sh
   git config user.email "ID+USERNAME@users.noreply.github.com"
   ```

## What the commit check blocks

Passwords, keys and tokens, even encrypted ones; public IP addresses; and personal email addresses. It checks files, commit messages and the commit author.

It cannot recognise your real domains and server names by itself. Put them in a text file outside this repo, one per line, and point to it:

```sh
git config vpsbuilder.privateNames ~/path/to/private-names.txt
```

Test the check with `uv run --locked pytest tests/repo`.
