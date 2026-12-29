# Make an app fit the server

For whoever builds the app: you, or a coding agent in the app's own repo. This file works on its own, so you can copy it there.

- **New app:** follow parts 1 to 5.
- **Existing app:** read part 1, then go through the table in part 6.

The server runs your app as one container from one image, next to other apps that must never affect each other. That is why it is strict. An app that breaks a rule does not get an exception: it is refused, or it does not start.

## 1. The rules

| The server | So your app must |
|---|---|
| Runs it as a user that is not root, without any extra rights | Never need root, not even at the start |
| Makes the whole disk read-only, except the folders you name | Write only to those folders and to `/tmp` |
| Stops it when it uses more memory than its limit | Fit in it, also when busy |
| Gives secrets as files, never as variables | Read `/run/secrets/NAME` |
| Asks a health address, and expects 200 within a minute of starting | Have one that needs no login, such as `/healthz` |
| Does HTTPS itself and passes plain HTTP on | Listen on one HTTP port, on all addresses (`0.0.0.0`) |
| May restart it at any moment | Stop when told to (SIGTERM), and lose nothing |
| Keeps what it prints, up to 50 MB, and sends it to the owner's monitoring | Log to the screen, not to files, and never log secrets or personal data. More than 50 lines a second for long are left out there |
| Sends the owner an email when the health address fails for 2 minutes | Answer 200 there only when the app really works, and do not fail because another company's service is down |
| Gives every request an ID, in the header `X-Request-ID` | Put it in every line it logs about that request, as `request_id` |

**What it can reach:** the internet, its own databases and its own workers. Not other apps, not the server, not your devices.

## 2. The image

This is the example from `examples/app` in the vps-builder repo. The same ideas work for every language.

```dockerfile
# An exact version and digest, so that the same code always gives the same image.
FROM docker.io/library/python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193

# The server runs the app as this number. Put the same one in the app file, as "user".
RUN adduser --disabled-password --uid 1000 app \
    && mkdir /data && chown app:app /data

# Before COPY, which would make the folder with the rights of the file, and closed to the app.
WORKDIR /app

# --chmod, because files that only you can read on your computer stay that way in the image.
COPY --chmod=0555 start /usr/local/bin/start
COPY --chmod=0444 app.py .

USER 1000
EXPOSE 8080
ENTRYPOINT ["start"]
CMD ["python3", "app.py"]
```

- This image is based on Alpine. On Debian or Ubuntu, write `useradd --uid 1000 app` instead of `adduser ...`. Some images have a user already, such as `node` with number 1000.
- To copy a whole folder, write `COPY --chmod=a+rX . .`. The capital `X` keeps folders open to the app.
- `start` is only for programs that read variables instead of files. See part 3.
- **Never copy a secret into the image,** not even in a step that deletes it again. Everyone who has the image can read it.
- Add a `.dockerignore` with at least `.git`, `.env` and `dev-secrets`.

## 3. Secrets

**If you can change the code,** read the file and remove spaces and line ends around the value:

```python
Path("/run/secrets/mail_password").read_text().strip()
```

**If the program only reads variables,** start it through this script. It turns `/run/secrets/mail_password` into `$MAIL_PASSWORD` inside the container only. Change the middle part to what your program expects.

```sh
#!/bin/sh
# For programs that only read variables: turns every secret file into one, so
# /run/secrets/mail_password becomes $MAIL_PASSWORD. Then it starts the program.
# "docker inspect" does not show these, unlike variables in a Compose file.
set -eu

for file in /run/secrets/*; do
    [ -f "$file" ] || continue
    name=$(basename "$file" | tr '[:lower:]' '[:upper:]')
    export "$name=$(cat "$file")"
done

# Put together whatever else your program expects. The user is always "app".
if [ -n "${POSTGRES_PASSWORD:-}" ]; then
    export DATABASE_URL="postgres://app:$POSTGRES_PASSWORD@postgres:5432/app"
fi

# exec, so that the program itself is told to stop, and not this script.
exec "$@"
```

Settings that are not secret, such as a log level, go in the app file under `environment`.

## 4. Databases, queues and background jobs

Ask for a database in the app file. The app gets its own, which nothing else can reach. The user is always `app`, and the password is in `/run/secrets/<name>_password`.

| `needs` | Address | Good to know |
|---|---|---|
| `postgres` | `postgres:5432` | The database is called `app` |
| `redis` | `redis:6379` | Keeps its data. When full, it refuses new entries and never drops old ones, so give cache entries an expiry time |
| `clickhouse` | `clickhouse:8123` (HTTP) or `clickhouse:9000` (its own protocol) | Needs at least 512 MB. Insert many rows at once, not one by one |

- **Keep trying to connect.** After a restart of the server, the app can be up before its database.
- **Change the database's tables in the start command,** before the website starts, for example `command: [sh, -c, "npm run migrate && exec node server.js"]`. It runs at every start, so repeating it must be harmless.

**Background jobs** are workers: the same image with another command, running next to the website. A job that runs on a schedule keeps the schedule itself, for example `[sh, -c, "while true; do node report.js; sleep 3600; done"]`. `cron` does not work, because it needs root.

**Backups** happen by themselves every 20 minutes. They include every database under `needs` and every folder under `writable`, but nothing under `scratch`. What the app has to do for it:

- **In PostgreSQL, use only the database `app` and the user `app`.** If the app creates another one, its backups fail until that is gone. Several schemas in the database are fine.
- **Do not count on two databases matching to the second.** They are copied a few seconds apart, so after a restore the newest entries in PostgreSQL can be missing in ClickHouse. Make it possible to fill in what is missing, or live with the gap.
- **Write a file under a temporary name, then rename it.** A backup can run at any moment, and would otherwise contain half of it.
- **Deleted personal data stays in old backups for up to 13 months.** Say so in your privacy policy. After a restore, delete it again.

Another kind of database is a new folder in `roles/apps/adaptors` of vps-builder. The `README.md` there tells how.

## 5. Try it, then put it on the server

### On your computer

This Compose file applies the server's rules, so most problems show up here. The server never uses it.

```yaml
# Runs the app on your own computer under the rules of the server, so that problems show
# up here. The server does not use this file. Example: docker compose up --build
name: blog

# What the server does to every container.
x-rules: &rules
  read_only: true
  cap_drop: [ALL]
  security_opt: ["no-new-privileges:true"]
  tmpfs: ["/tmp:mode=1777"]

x-app: &app
  <<: *rules
  build: .
  image: blog
  user: "1000:1000"
  init: true
  environment: {LOG_LEVEL: info}
  volumes:
    - data:/data
    - ./dev-secrets:/run/secrets:ro
  networks: [edge, private]
  depends_on:
    postgres: {condition: service_healthy}

services:
  web:
    <<: *app
    mem_limit: 256m
    cpus: 0.5
    pids_limit: 100
    ports: ["127.0.0.1:8080:8080"]

  mailer:
    <<: *app
    command: [python3, app.py, worker]
    mem_limit: 128m
    cpus: 0.25
    pids_limit: 50

  # The same image and address as on the server: postgres:5432, user app, database app.
  postgres:
    <<: *rules
    image: docker.io/library/postgres:18-trixie@sha256:6ffe8a1f493d046f17c6ba72238347d9b9c63bf90d1dd385ecee394942eaf8bc
    user: "999:999"
    tmpfs: ["/tmp:mode=1777", "/var/run/postgresql:mode=1777"]
    environment:
      POSTGRES_USER: app
      POSTGRES_DB: app
      POSTGRES_PASSWORD_FILE: /run/secrets/postgres_password
    volumes:
      - postgres:/var/lib/postgresql
      - ./dev-secrets:/run/secrets:ro
    networks: [private]
    healthcheck:
      test: [CMD, pg_isready, --host=127.0.0.1, --username=app]
      interval: 2s
      retries: 30
    mem_limit: 512m
    cpus: 1
    pids_limit: 200

networks:
  edge:
  private: {internal: true} # databases have no way to the internet

volumes:
  data:
  postgres:
```

Make secrets for your computer only, and keep them out of git:

```sh
echo dev-secrets >> .gitignore
mkdir dev-secrets
openssl rand -hex 24 > dev-secrets/mail_password
openssl rand -hex 24 > dev-secrets/postgres_password
chmod -R a+rX dev-secrets # the users in the containers have other numbers than you
docker compose up --build
```

It fits when all of these are true:

- [ ] `curl -i http://localhost:8080/healthz` answers 200
- [ ] The log has no "permission denied" and no "read-only file system"
- [ ] `docker stats` shows memory well below the limit while you use the app
- [ ] `docker compose stop` takes a second or two, not ten
- [ ] After `docker compose restart`, everything you saved is still there

### Publish the image, and keep it private

**Never make the image public.** Your code is in it. Everyone who can download it can read the code, look for mistakes in it at their leisure, and find any secret that was left in by accident. GitHub keeps a new image private, and one that was made public can never be made private again.

1. Look for files that do not belong in the image, such as `.env`, `.git` or a copy of a database:

   ```sh
   docker build -t ghcr.io/YOU/blog:1.0.0 .
   docker run --rm --entrypoint ls ghcr.io/YOU/blog:1.0.0 -laR .
   ```

   Build it for the server's processor. If your computer has another one, add `--platform linux/amd64`.

2. Log in and push it. The password is a classic token of your own GitHub account with the right `write:packages`. It stays on your computer and never goes on the server:

   ```sh
   docker login ghcr.io --username YOU
   docker push ghcr.io/YOU/blog:1.0.0
   ```

   Copy the digest that the last line prints. It starts with `sha256:`.

3. Only the first time: let the server's own GitHub account read this image. On GitHub, open your profile, **Packages**, the image, then **Package settings**. Click **Invite teams or people**, enter that account, and choose the role **Read**. If the page says that access is inherited from a repository, turn that off first, so that the account never gets into your code repo.

That account has a token that can only read images, and only the server has it. Step 7 of `docs/setup.md` in the vps-builder repo tells how to make both, once for all apps. Another registry than GitHub's works too, if it takes a name and a password.

### Describe it in `my-servers`

`my-servers` is your private config repo. The file's name is the app's name: `apps/web1/blog.yml` is the app `blog` on the server `web1`.

```yaml
image: ghcr.io/YOU/blog:1.0.0@sha256:... # the digest from above
domains: [blog.example.com]
port: 8080
health: /healthz
user: 1000
memory: 256m
cpus: 0.5
processes: 100
```

These eight are required. The rest is optional:

| Setting | Example | Meaning |
|---|---|---|
| `release` | `{image: ghcr.io/YOU/blog, key: ...}` | Instead of `image`: new versions arrive by themselves, see below |
| `command` | `[python3, app.py]` | Replaces `CMD` of the image. `ENTRYPOINT` stays |
| `writable` | `[/data]` | Folders to keep. They live in `/srv/apps/blog/data` on the server |
| `scratch` | `[/var/cache/blog]` | Writable, but in memory: it is lost at a restart and counts towards `memory`. `/tmp` is always there |
| `environment` | `{LOG_LEVEL: info}` | Variables that are not secret |
| `secrets` | `[mail_password]` | Each becomes the file `/run/secrets/NAME` |
| `needs` | `{postgres: {memory: 512m}}` | Databases, see part 4. `cpus` is 1 if left out |
| `workers` | `{mailer: {command: [...], memory: 128m, cpus: 0.25, processes: 50}}` | Background jobs, see part 4 |
| `upload_limit` | `1MB` | Largest upload. 10MB if left out |
| `response_timeout` | `30s` | How long a visitor waits for the first part of an answer. 60s if left out |
| `ab_test` | `{name: checkout, versions: [...]}` | Shows visitors different versions, see below |
| `login` | `{user: owner}` | Asks everyone for a password first, see "A private copy" below |
| `outside_check` | `every_minute` | Only matters with three or more websites: this one stays one of the two that are checked from the internet every minute. The others are checked less often |

If the app has secrets or databases, put the values in `apps/web1/blog.sops.yml`:

```yaml
mail_password: "..."
postgres_password: "..." # make it with: openssl rand -hex 24
```

Encrypt that file **before** you commit it:

```sh
sops encrypt --in-place apps/web1/blog.sops.yml
```

Point the domain to the server. Then, in the `vps-builder` folder:

```sh
bin/apply ../my-servers --tags apps
bin/verify ../my-servers
```

`--tags apps` skips the hardening of the server, so it takes a few minutes less.

### Let new versions arrive by themselves

With a fixed `image`, every update means a new digest in the app file and another `bin/apply`. With `release`, the server looks every minute for a new version that you signed, and starts it:

```yaml
release:
  image: ghcr.io/YOU/blog # without a tag or digest
  key: | # the public half of the app's signing key
    -----BEGIN PUBLIC KEY-----
    ...
    -----END PUBLIC KEY-----
```

GitHub makes and signs these versions, at every push to `main`. The file `deploy-workflow/README.md` in the `vps-builder` folder tells how to make the key and which workflow to add to the app's repo. Publish the first version before you run `bin/apply` with `release`. If that version does not start, publish a fixed one and run `bin/apply` again.

- **Only what you signed runs.** The signature names the app, so the key of one app cannot release another. An older version is refused too.
- **A backup comes first.** Then the new version has a minute to answer 200 at the health address. If it does not, the server starts the old one again and never tries that version a second time.
- **Visitors wait a second or two** while the container is replaced. They see no error, as long as the app finishes the requests it already has when it is told to stop (SIGTERM).
- **To go back by hand,** run `bin/rollback ../my-servers web1 blog` in the `vps-builder` folder. The app stays on that version until you publish a newer one.
- **The database does not go back with it.** So every change to its tables must also work with the version before. To remove or rename a column, first publish a version that no longer uses it, and remove it in the next one.

### Compare two versions with an A/B test

An A/B test shows some visitors another version, so that you can measure which one works better:

```yaml
ab_test:
  name: checkout
  versions:
    - {name: a, share: 80}
    - {name: b, share: 20, environment: {CHECKOUT: one-page}}
```

- **The shares add up to 100.** Each new visitor gets a version at random. The cookie `ab_checkout` keeps them on it for 30 days.
- **What differs is up to you:** a setting under `environment`, as here, or another release. For that, give the version `follow: release-b`, and it runs what you publish under the tag `release-b`.
- **The app does the measuring.** It gets the variables `AB_TEST` (`checkout`) and `AB_VERSION` (`a` or `b`). Save both with every event, for example in ClickHouse, and compare them there. Save an ID for each visitor too: the version alone does not tell how many people there were.
- **Workers get neither variable,** and do what the first version does. If a job has to know the visitor's version, the app writes it into the job.
- **Both versions share the databases and files,** so both must work with the same tables. A bug in version b can also damage data that version a uses.
- **Each version is a container of its own** and needs the app's `memory` again.
- **Give style sheets and scripts names that change with their content,** as most build tools do. Cloudflare keeps such files for all visitors, so version b could otherwise get a file of version a.
- **If a version stops,** its visitors see the first one until it is back. The app reports the version that really answered.
- **Do not change the shares in the middle of a test.** Visitors who already have a version keep it, so the groups would no longer match the shares. Start a test with a new name instead.
- **A person with two devices may see both versions.** If that matters, let the app choose by account instead.
- **To end the test,** keep only the winner with `share: 100`, and run `bin/apply` again. Nobody gets a cookie then.
- **To compare countries,** give each server its own versions. Be careful with the result: it also contains every other difference between the countries. Splitting visitors inside each country is more reliable.

In the EU and some other places, the cookie and the measuring may need the visitor's consent.

### A private copy to try things on

A staging copy is an app of its own, with its own address, databases and passwords. Only people with the password see it. For the app `blog`, make `apps/web1/blog-staging.yml`:

```yaml
release:
  image: ghcr.io/YOU/blog
  key: | # the same as in blog.yml
    ...
  app: blog # whose signature it accepts
  follow: staging # the tag it runs
login: {user: owner}
domains: [staging.example.com]
# and the rest as in blog.yml, with less memory if that is enough
```

Make a hash of a long password on the server, and save it as `login_hash` in `apps/web1/blog-staging.sops.yml`:

```sh
sudo docker exec -it web-caddy-1 caddy hash-password
```

- **The app never sees this password.** Its own logins, if it has any, work as always, unless they use the header `Authorization`: the server removes that one. Programs that send this header, such as a phone app, cannot get in. Leave `login` out for those.
- **To try an A/B test,** give the copy the same `ab_test`. Open `https://staging.example.com/.ab/b` to see version b, and `/.ab/a` to go back.
- **To publish what you tried,** start the workflow `promote` by hand, and name the commit that you tried. The real app then gets exactly the same image, without a new build. See `deploy-workflow/README.md`.
- **Never load real user data into it.** It is easier to make a mistake there.

## 6. An app that exists already

Look for each of these in the app, its `Dockerfile` and its Compose file.

| What it does now | What to do |
|---|---|
| Runs as root, or has no `USER` line | Create a user as in part 2, and `chown` only the folders it writes to |
| Starts as root and changes user itself (`gosu`, `su-exec`, `PUID`) | Remove that step. The folders under `writable` already belong to the right user |
| Listens on port 80 or 443 | Port 80 works, but a number above 1024 is safer. HTTPS inside the app has to be turned off |
| Listens on `localhost` | Change it to `0.0.0.0` |
| Reads passwords from variables or `.env` | Use the `start` script from part 3 |
| Has a password in the image or in git | Take it out, **and replace the password**: it stays in the history |
| Brings its own database in Compose | Remove it there and use `needs`. Change its address to `postgres`, `redis` or `clickhouse` |
| Shares one database with other apps | Give it its own, and copy its data over |
| Keeps its data in SQLite | Change it to `postgres`. Backups copy files while the app is running, and an SQLite file copied in the middle of a change can be broken |
| Uses MySQL or MariaDB | Change it to `postgres`, or add an adaptor for it first |
| Saves uploads next to the code | Move them to a folder such as `/data`, and list it under `writable` |
| Writes caches, sessions or compiled templates | List these folders under `scratch` |
| Writes log files | Print to the screen instead |
| Uses `cron` or `supervisor`, or starts several programs | One worker for each |
| Redirects HTTP to HTTPS | Trust the header `X-Forwarded-Proto`, or turn the redirect off. Otherwise it redirects forever |
| Looks at visitors' addresses | Use `X-Forwarded-For`. It has one address, and visitors cannot fake it. Tell your framework to trust the proxy |
| Accepts only certain domain names | Allow every domain in `domains`. The health check uses the first one |
| Needs the Docker socket, `privileged`, `cap_add` or the host's network | It cannot run here. Look for another way to do it |
| Unpacks programs into `/tmp` and runs them | Programs cannot run from `/tmp`. Unpack them while building the image |
| Has no health address | Add one, or use a page that always answers 200 without a login |
| Has a `HEALTHCHECK` in its `Dockerfile` | It is ignored. The server asks the address in `health` |

### Moving the data

Put the app on the server first and let it start with an empty database. Then replace that database with the old one. For PostgreSQL:

1. Where the old database runs, save it to a file. The two options leave out users that do not exist on the new server:

   ```sh
   pg_dump --no-owner --no-privileges OLD_DATABASE > old-database.sql
   ```

2. Copy the file to the server, become root there with `sudo -i`, and go to its folder.
3. Stop the app and its workers, so that nothing writes in between. Then empty the database, load the file, and start them again. `mailer` is the worker in this example:

   ```sh
   docker stop app-blog-web-1 app-blog-mailer-1
   docker exec app-blog-postgres-1 psql -U app -d postgres -c "DROP DATABASE app" -c "CREATE DATABASE app"
   docker exec -i app-blog-postgres-1 psql -U app -d app -v ON_ERROR_STOP=1 --single-transaction < old-database.sql
   docker start app-blog-web-1 app-blog-mailer-1
   ```

   **`DROP DATABASE` deletes what the new app has stored so far.** If the third line shows an error, nothing was loaded: fix the cause and repeat from the second line.
4. Delete `old-database.sql` from the server.

Files go into `/srv/apps/blog/data/app/` followed by the folder's name, such as `/srv/apps/blog/data/app/data` for `/data`. They must belong to the app's user **as the server sees it**: 1000000 plus its number, so `chown -R 1001000:1001000` for user 1000.

## 7. When it does not start

`bin/apply` stops, names the app, and prints the last lines of its log. A mistake in the app file is found before anything on the server changes.

| Message | Usual cause |
|---|---|
| "did not answer 200 within a minute" | Wrong `port` or `health`, it listens on `localhost`, or it redirects to HTTPS |
| "Permission denied" on the app's own files | They belong to root in the image and nobody else may read them. Copy them with `--chmod=a+rX`, as in part 2 |
| "denied", "unauthorized" or "no basic auth credentials" | The server may not download the image. Give its account the role **Read** (part 5), or replace its token if that expired |
| "Read-only file system" | Add the folder to `writable` or `scratch` |
| "exec format error" | The image was built for another processor |
| It restarts again and again without a message | Too little `memory`. `docker inspect NAME` shows `"OOMKilled": true` |
| "resource temporarily unavailable" | `processes` is too low. Threads count too |

On the server, `sudo docker logs app-blog-web-1` shows the whole log.

## 8. What the server cannot do for you

The server keeps a broken-into app away from other apps, from the server and from your devices. **It cannot stop someone from using a mistake in the app itself,** such as reading other users' data through your own website. Check these before the app gets real users:

- [ ] **Updates:** turn on Dependabot alerts in the app's GitHub repo, and publish a new image when a library has a security fix. Build with a newer base image now and then. The server updates itself, but never what is inside your image.
- [ ] **Passwords of users:** store them with Argon2id or bcrypt, never as text or with a fast hash. A login service or your framework's own login is safer than one you write.
- [ ] **Guessing passwords:** limit how often someone can try. The server does not do that.
- [ ] **Who may see what:** check on every request that this user may see this record, and not only that they are logged in.
- [ ] **Input:** use your database library's parameters and never put input into SQL yourself. Let the template engine escape what users typed.
- [ ] **Cookies:** `Secure`, `HttpOnly` and `SameSite=Lax`, and your framework's protection against forged forms (CSRF).
- [ ] **Uploads:** check type and size, choose the file name yourself, and never run or include them.
- [ ] **Debug mode is off,** and error pages show no code or settings.
- [ ] **Payments:** use a hosted checkout, so that card data never reaches the server.
- [ ] **Logs:** no passwords, tokens or personal data.

## 9. For a coding agent

Put this in the app's `CLAUDE.md` or `AGENTS.md`, next to a copy of this guide:

```markdown
This app runs on a server built with vps-builder. `app-guide.md` has the rules; follow them.

- The container never runs as root, has no Linux capabilities, and its disk is read-only except `/tmp` and the folders under `writable` and `scratch`.
- Secrets are files in `/run/secrets/`. Never put one in the image, in git, in `environment` or in the log.
- The image stays private. Never publish it anywhere else and never change its visibility.
- Go through part 8 for every change that touches logins, users' data, uploads or payments.
- One HTTP port on 0.0.0.0, a health address without a login, and a clean stop on SIGTERM.
- Databases are reached by name (`postgres:5432`, `redis:6379`, `clickhouse:8123`) as user `app`. Keep trying to connect.
- In PostgreSQL, never create another database or user: only the database `app` is backed up. Write files under a temporary name, then rename them.
- Background jobs are workers with their own command, never cron.
- Log one line of JSON per event to the screen, with the request's `X-Request-ID` as `request_id`.
- A push to `main` goes live by itself. Every change to tables must also work with the version before, and with every version of an A/B test that runs. Remove or rename a column only after a release that no longer uses it.
- In an A/B test, save `AB_TEST`, `AB_VERSION` and an ID of the visitor with every event.
- Prove a change with `docker compose up --build` and the checklist in part 5. If something needs a rule to be loosened, stop and ask.
```
