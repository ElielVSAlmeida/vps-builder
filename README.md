# vps-builder

Turns a fresh Ubuntu 26.04 VPS into a hardened host that runs several Docker apps behind Caddy. It is built with Ansible and runs from your computer over SSH.

**Status:** it hardens a server and proves it (phase 1). Docker, Caddy and apps come next. It has only been tried on virtual machines, not yet at a hosting provider.

- To set up a server, follow [docs/setup.md](docs/setup.md).
- For the requirements and phases, see [docs/PRD.md](docs/PRD.md).

## Set up a clone

You need Linux on x86-64, [uv](https://docs.astral.sh/uv/) and Git.

1. Install Ansible and its collections into `.venv/` and `collections/`:

   ```sh
   uv sync --locked
   uv run --locked ansible-galaxy collection install --no-deps -r requirements.yml
   ```

2. Install the secret scanner, SOPS and age into `.tools/`. It stops if a download does not match its expected checksum:

   ```sh
   tools/install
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
