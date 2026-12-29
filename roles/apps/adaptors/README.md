# Adaptors

An adaptor lets an app ask for a database, a queue or another service with one line, such as `needs: {postgres: {memory: 512m}}`. Each folder here is one adaptor. **A new one is a new folder and one line in the app guide. No other code has to change.**

Every app gets its own copy of the service. It has no way to the internet, only that app and its workers can reach it, and it runs under the same strict rules as an app.

## What the app sees

| | |
|---|---|
| Address | the adaptor's name and port, such as `postgres:5432` |
| User | `app` |
| Password | the file `/run/secrets/<name>_password` |

## Adding one

1. Create `<name>/adaptor.yml`, with a short name in small letters. The app will use this name as the address.
2. Add config files next to it, if the service needs any.
3. Add its address to the table in part 4 of `docs/app-guide.md`, so that app developers know about it.
4. Run `uv run --locked pytest tests/repo/test_adaptors.py tests/repo/test_app_guide.py`. It takes a second and finds missing or wrong settings.
5. Run the server tests. The test app uses every adaptor in this folder, so they prove that yours starts with its smallest memory, refuses a wrong password, keeps its data, and cannot be reached by other apps.

### Settings in `adaptor.yml`

| Setting | Required | Meaning |
|---|---|---|
| `image` | yes | Image with version **and** digest: `docker.io/library/redis:8@sha256:…` |
| `port` | yes | The port that the app connects to |
| `user` | yes | Number of the user in the image that runs the service, never 0 |
| `data` | yes | The folder in the container that must survive a restart. Often the image's `VOLUME`. |
| `ready` | yes | Command that succeeds once the service answers. Runs in its container. |
| `login` | yes | Shell command that succeeds only if `$PASSWORD` lets the user `app` in. It must connect to the service by name, because many services let anyone in from `localhost`. |
| `least_memory` | yes | The smallest amount it works with, in MB, such as `128m`. Apps that give it less are refused. |
| `processes` | yes | How many processes and threads it may have |
| `copy` | yes | Command for backups that prints a copy of everything while the service runs. See below. |
| `load` | yes | Command that reads such a copy from its input and puts it into an empty service |
| `contents` | yes | Command that prints one number: how much is in it, such as keys or tables with rows. 0 must mean empty. |
| `load_while` | | `stopped`, if the service only reads a copy when it starts. `load` then runs alone in a container of its own, with the same data folder. |
| `command` | | Replaces the image's command |
| `environment` | | Variables. Never put a password here: they show up in `docker inspect`. |
| `scratch` | | Folders that must be writable but may be lost. `/tmp` is always there; everything else is read-only. |
| `files` | | Config files: the template next to `adaptor.yml`, and its path in the container |
| `change_password` | | Command that takes over a new password. Only for services that store it in their data, like PostgreSQL. It runs on every `bin/apply`, so repeating it must be harmless. |
| `shared_memory` | | Size of `/dev/shm` in bytes, if 64 MB is too little |
| `open_files` | | How many files it may have open, if the default is too low |
| `stop_seconds` | | How long it may take to stop, if 10 seconds is too short |

`adaptor.yml` and the config files are templates. They can use:

- `adaptor_memory_bytes`: what the app file gives it. Most services need to be told, or they take more than they have and are killed.
- `adaptor_password`: only in the config files. Prefer the password file, or a hash if the service accepts one.

### Backups

`copy`, `load` and `contents` run in the service's container, so they can read its password from `/run/secrets/<name>_password`.

- **`copy` must fail if anything is missing.** Its exit code decides whether the copy is kept. If the service can hold more than `copy` prints, check for that and stop, as PostgreSQL does here.
- **Use the service's own way to make a copy.** Its files change while it runs, and a copy of them may not start.
- **If it can only write to a file,** let it write below `data`, print the file, and remove it with `trap`. `/tmp` is part of the container's memory.
- **`load` must fail if the copy is damaged.** It does not have to notice that the end is missing, because the backup program checks that everything arrived.
- **`contents` must fail if the service does not answer,** and never print 0 then. The monthly test would think that the service is empty, and accept an empty copy. In a shell, only the last command of a pipe counts, so check the first one yourself. Leave out entries that expire by themselves.

### Common problems

- **It wants to start as root.** Many images start as root only to change the owner of the data folder, which is already right here. Set `user` to the number the service ends up with. `docker run --rm --entrypoint id IMAGE NAME` prints it.
- **"Read-only file system" in the log.** Add that folder to `scratch`, or point the service to a folder below `data`.
- **It takes a password only as a variable.** Look for a variable that ends in `_FILE`, or set the password in a config file, as Redis and ClickHouse do here.
