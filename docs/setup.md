# Set up a server

This turns a freshly rented Ubuntu 26.04 server into one that only you can log in to, through a WireGuard tunnel. Plan for about an hour the first time; most of it is preparation.

You work with two folders next to each other. Each one is its own git repository ("repo"):

```
projects/
├── vps-builder/   this project: the tool. It holds nothing of yours, so it can be public
└── my-servers/    your config repo: addresses, people and encrypted secrets. Private forever
```

`vps-builder` exists already. You create `my-servers` in step 2, and may give it another name.

WireGuard runs on both ends of the tunnel. `bin/apply` installs it on the server, but never changes your own computer, so there you install it yourself.

## 1. Prepare your computer

1. Follow "Set up a clone" in the [README](../README.md).
2. Install [WireGuard](https://www.wireguard.com/install/) on your computer.
3. The README had you download `sops`, `age` and `betterleaks` into the hidden folder `.tools`. Tell your terminal to look for commands there too. Run this in the `vps-builder` folder:

   ```sh
   export PATH="$PWD/.tools:$PATH"
   ```

   It installs nothing and lasts until you close the terminal. If a new one says `sops: command not found`, run it again.

4. Create an SSH key if you have none, with `ssh-keygen -t ed25519`. **Give its `.pub` file to your provider when you rent the server.** `bin/apply` logs in with a key and never with a password.

## 2. Create `my-servers`

1. In the `vps-builder` folder, copy the example to a new folder next to it:

   ```sh
   cp -r examples/config ../my-servers
   ```

2. Create the key that decrypts your secrets:

   ```sh
   mkdir -p ~/.config/sops/age
   age-keygen -o ~/.config/sops/age/keys.txt
   ```

   Put the public key it prints in `../my-servers/.sops.yaml`.

3. **Save a copy of `keys.txt` offline now**, for example printed or on a USB stick in a safe place. Without it, nobody can read your secrets again (S3).

## 3. Fill it in

| File in `my-servers` | What to change |
|---|---|
| `inventory.yml` | The server's public addresses. `provider_user` is the account your provider gave you, often `ubuntu` or `root` |
| `group_vars/all.yml` | Your name and devices, with their public keys |
| `host_vars/web1/main.yml` | The server's time zone. Updates and restarts happen there between 02:00 and 05:00. Leave `web_mode` and `cloudflare_client_ca` for step 7 |
| `host_vars/web1/secrets.sops.yml` | The server's WireGuard key and your password hash |

Create the WireGuard keys in a third folder, so that git never sees them. `umask 077` makes the files readable only by you:

```sh
umask 077
mkdir ~/wireguard-keys
wg genkey > ~/wireguard-keys/laptop.key
wg genkey > ~/wireguard-keys/server.key
wg pubkey < ~/wireguard-keys/laptop.key
wg pubkey < ~/wireguard-keys/server.key
```

The last two commands print the public keys: first the laptop's, then the server's.

| Value | Where it comes from |
|---|---|
| `ssh_key` | The `.pub` file of the key from step 1 |
| `wireguard_public_key` of a device | The laptop's public key |
| `wireguard_private_key` of the server | The contents of `server.key`. Delete the file once the secrets are encrypted |
| `people_password_hashes` | `openssl passwd -6`, which asks for a password. Use a long one from a password manager: it is for `sudo` and the web console |

Then encrypt the secrets and check the result:

```sh
cd ../my-servers
sops encrypt --in-place host_vars/web1/secrets.sops.yml
./check-secrets
```

Only when that finds nothing, turn the folder into a git repository:

```sh
git init
git add .
git commit -m "first config"
```

If you also keep it on GitHub, make that repository **private**.

To change a secret later, use `sops host_vars/web1/secrets.sops.yml`. It opens your editor and encrypts again when you save.

## 4. Turn the tunnel on

Import this on your computer, with your own values, and turn it on. It connects as soon as the server is ready.

```ini
[Interface]
PrivateKey = <contents of laptop.key>
Address = 10.90.0.2/24

[Peer]
PublicKey = <public key of the server>
Endpoint = 192.0.2.10:51820
AllowedIPs = 10.90.0.1/32
```

## 5. Run it

In the `vps-builder` folder:

```sh
bin/apply ../my-servers
```

It asks for your `sudo` password, the one you made the hash from. The first run takes 5 to 10 minutes. If it stops, read the message, fix the cause and run it again: it continues safely. Your provider's account keeps working until your own login has worked, and public SSH closes only after a login through the tunnel has worked.

Then check the server from outside, on a computer that is not on the server's network:

```sh
bin/verify ../my-servers
```

If your internet connection has no IPv6, that scan cannot run and counts as a failure. Run it from somewhere else with `--scan-through "ssh other-computer"`, or accept the gap with `--accept-no-ipv6-scan`.

## 6. Check by hand

`bin/verify` cannot test these:

- [ ] **Web console (A6):** log in once through your provider's web console with your name and `sudo` password. It is the way in when everything else fails.
- [ ] **Provider's firewall (N2):** if there is one, deny all inbound traffic except TCP 80, TCP 443, UDP 51820 and ping (ICMP, on IPv4 and IPv6). `bin/verify` uses ping to know that the server is really there when all its ports look closed. Some providers allow whatever no rule matches, so make the last rule deny everything. Many cover only IPv4. **This also blocks the way back in when the tunnel breaks**, so remember where to allow TCP 22 for a moment.
- [ ] **Offline key copy (S3):** open the copy of `keys.txt` and compare it with the original.

## 7. Get ready for the first app

The server runs no apps yet. Steps 7 and 8 are needed once, before the first one.

Choose how visitors reach your websites, with `web_mode` in `host_vars/web1/main.yml`:

| `web_mode` | Who gets in | Choose it when |
|---|---|---|
| `cloudflare` | Only visitors that come through your own Cloudflare account. It hides the server's address and stops attacks before they reach you | Your domain is on Cloudflare. The free plan is enough |
| `direct` | Everyone | It is not. Remove `cloudflare_client_ca` too, and point the domain's `A` and `AAAA` records to the server |

HTTPS certificates come from Let's Encrypt by themselves in both.

### Only for `cloudflare`

Every Cloudflare customer reaches your server from the same addresses, so the addresses alone prove nothing. A certificate of your own proves that a visitor came through **your** account.

1. Make it in the folder with your WireGuard keys. Its two parts are an authority, which the server trusts, and a certificate that it signed, which Cloudflare shows:

   ```sh
   cd ~/wireguard-keys
   openssl req -x509 -newkey rsa:4096 -nodes -days 1825 -subj "/CN=my servers" -keyout ca.key -out ca.crt
   openssl req -new -newkey rsa:4096 -nodes -subj "/CN=cloudflare" -keyout zone.key -out zone.csr
   echo "basicConstraints=CA:FALSE" > zone.ext
   openssl x509 -req -in zone.csr -CA ca.crt -CAkey ca.key -days 1825 -extfile zone.ext -out zone.crt
   ```

2. In Cloudflare, open your domain, then **SSL/TLS**:
   - **Overview:** set the encryption mode to **Full (strict)**.
   - **Origin Server**, tab **Authenticated Origin Pulls**, section **Zone-level:** upload `zone.crt` and `zone.key`, then turn it on. The **Global** switch is not enough, because all customers share that certificate.
   - **Edge Certificates:** leave **Always Use HTTPS** off. The server does this itself, and it could get in the way of Let's Encrypt.
3. Under **DNS**, add an `A` and an `AAAA` record for the app's domain that lead to the server, with the orange cloud on (**Proxied**). The free certificate covers `blog.example.com`, but not `a.blog.example.com`.
4. Put the contents of `ca.crt` in `host_vars/web1/main.yml`. It is not secret:

   ```yaml
   cloudflare_client_ca: |
     -----BEGIN CERTIFICATE-----
     ...
     -----END CERTIFICATE-----
   ```

5. Delete `ca.key`, `zone.key` and the other new files. Cloudflare has what it needs, and a new set takes a minute.

The certificate lasts 5 years. `bin/verify` fails during its last month. Then repeat these steps: change the server first and Cloudflare right after, because the websites are down in between.

**Do not write down the server's address anywhere public.** Cloudflare hides it, but old DNS records and emails sent by the server can give it away.

### Let the server download private images

An app's image contains its code, so it should never be public. The server gets a GitHub account of its own that can read your images and nothing else. If someone breaks into the server, they cannot reach your code repos or change an image. Do this once:

1. Create a second GitHub account for the server, with two-factor login. GitHub allows one extra free account if it only runs a machine. Do not give it access to any repository.
2. Logged in as that account, open **Settings**, **Developer settings**, **Personal access tokens**, **Tokens (classic)**. Make a token with **only** `read:packages` ticked, that expires after a year. The newer "fine-grained" kind does not work for images.
3. Run `sops host_vars/web1/secrets.sops.yml` and add this. Each server gets its own token:

   ```yaml
   registry_logins:
     - registry: ghcr.io
       user: SECOND_ACCOUNT
       token: ghp_...
   ```

4. After the first push of each app, give that account the role **Read** on its image. Part 5 of [app-guide.md](app-guide.md) tells where.

`bin/verify` asks GitHub what the token may do. It fails if that is more than reading images, or if the token no longer works. An expired token does not stop apps that are running, but a new version or a new server needs it.

## 8. Give the backups a place

Every 20 minutes, the server encrypts the data of all apps and copies it to a storage at another company. `bin/apply` refuses an app until it knows where that is. The steps are for [Backblaze B2](https://www.backblaze.com/cloud-storage), where the first 10 GB are free.

**Each server gets its own bucket, key and password.** Otherwise one hacked server could read the backups of the others.

1. Create a Backblaze account with two-factor login. This account can delete every backup, so its password never goes on a server.
2. In its web console, open **Application Keys** and create a **master application key**. Then tell the Backblaze command line tool about it, in the `vps-builder` folder. `uvx` downloads the tool and runs it, without installing anything for good:

   ```sh
   uvx --from b2==5.0.4 b2 account authorize
   ```

3. Create the bucket. Bucket names are shared by all customers of Backblaze, so pick one that nobody else has:

   ```sh
   uvx --from b2==5.0.4 b2 bucket create \
     --lifecycle-rule '{"daysFromHidingToDeleting": 30, "daysFromUploadingToHiding": null, "fileNamePrefix": ""}' \
     BUCKET allPrivate
   ```

   The rule deletes a file 30 days after it was **hidden**, and never because it is old. **Do not add a rule that goes by age:** new backups reuse parts of old ones, so it would break all of them.

4. Create the server's key. It can hide files but not delete them, so whoever takes over the server cannot destroy the backups. The web console cannot make such a key, because its "Read and Write" also allows deleting:

   ```sh
   uvx --from b2==5.0.4 b2 key create --bucket BUCKET web1 listBuckets,listFiles,readFiles,writeFiles
   ```

   It prints two values: first the `key_id`, then the `key`. It shows the key only this once.

5. Forget the login on your computer again: `uvx --from b2==5.0.4 b2 account clear`
6. Make a password for the backups with `openssl rand -hex 24`. Then run `sops host_vars/web1/secrets.sops.yml` in `my-servers` and add this. The web console shows the address as the bucket's **Endpoint**:

   ```yaml
   backup_storage:
     url: s3:https://s3.REGION.backblazeb2.com/BUCKET
     key_id: KEY_ID
     key: KEY
   backup_password: <password>
   ```

7. **Save the backup password next to your offline copy of `keys.txt`** (S3). Without it nobody can read the backups, not even you.

`bin/apply` makes the first copies right away, so a mistake shows immediately. On the first Saturday of each month, the server also loads the newest copies into throwaway databases, to prove that they can be restored.

`bin/verify` fails if anything was not copied in the last 45 minutes, if old copies are missing, if the key can delete, or if the monthly test failed. **Run it at least once a week** until step 10 is done: before that, nothing else tells you when backups stop.

You can go back 24 hours by the hour, 7 days by the day, 4 weeks by the week and 12 months by the month. Personal data that a user asked you to delete therefore stays in old backups for up to 13 months. Say so in your privacy policy.

## 9. Put an app on it

[app-guide.md](app-guide.md) tells how to prepare the app and describe it in `my-servers`.

To let new versions of your apps arrive by themselves, do this once: make a public repo on GitHub, such as `YOU/deploy-workflow`, and put the contents of the folder `deploy-workflow` from here into it. Its [README](../deploy-workflow/README.md) tells what each app needs. GitHub never gets access to the server: the server looks for new versions itself, and only runs what was signed with the app's own key.

## 10. Get an email when something is wrong

You do this once, for all servers together. It takes two free accounts: **Grafana Cloud** keeps the logs and numbers for 14 days and sends the emails, and **Healthchecks.io** tells you when Grafana itself goes quiet. `bin/apply` sets up everything inside them.

**Full visitor addresses go to Grafana,** so that you can trace an attacker. They are personal data. Choose a region that fits where your visitors live, and name Grafana in your privacy policy.

1. Make an account at [Grafana Cloud](https://grafana.com/auth/sign-up/create-user) with two-factor login. It asks for a region, which cannot be changed later. Open your Grafana, at an address such as `https://YOU.grafana.net`.
2. **The server's token.** Open **Administration → Users and access → Cloud access policies** and create a policy with only the scopes `metrics:write` and `logs:write`. Add a token to it. It begins with `glc_`.
3. **The token for alerts.** Open **Administration → Users and access → Service accounts**, add one with the role **Editor**, and add a token to it. It begins with `glsa_`.
4. **The token for the checks from outside.** Open **Synthetic Monitoring** and start it if it asks. Under **Configuration → Access tokens**, make a token. The same pages show the address of its API for your region.
5. On [grafana.com](https://grafana.com), open your stack. The **Details** of Prometheus and of Loki show the address and the user number for sending.
6. Make an account at [Healthchecks.io](https://healthchecks.io) and add one check with a **period of 5 minutes** and a **grace time of 15 minutes**. Copy its ping address. Keep it private: whoever has it can make a silent Grafana look healthy.
7. In `my-servers`, run `sops group_vars/all.sops.yml`. Replace what is in it with this:

   ```yaml
   monitoring:
     email: YOU@example.com # where the alerts go
     grafana_url: https://YOU.grafana.net
     checks_url: https://synthetic-monitoring-api-REGION.grafana.net
     checks_from: Frankfurt # a city that Grafana offers, not the one your server is in
     metrics:
       url: https://prometheus-REGION.grafana.net/api/prom/push
       user: "123456"
     logs:
       url: https://logs-REGION.grafana.net/loki/api/v1/push
       user: "123456"
   monitoring_server_token: <begins with glc_>
   monitoring_grafana_token: <begins with glsa_>
   monitoring_checks_token: <token for the checks>
   monitoring_heartbeat_url: <ping address>
   ```

8. If your websites are behind Cloudflare, leave its **Bot Fight Mode** off. It can take Grafana's checks for an attack, and you would get emails about a site that works.
9. Run `bin/apply ../my-servers`. Wait 10 minutes, then run `bin/verify ../my-servers`.

Only the first token goes on your servers, and it can only send. The others stay in `my-servers`, so a hacked server cannot switch off its own alerts.

**Then try it.** An alert that lands in the spam folder is as bad as none:

- [ ] On the server, run `sudo docker stop app-blog-web-1`. An email arrives within 5 minutes. Start it again with `sudo docker start app-blog-web-1`. After 10 to 20 minutes, another email says it is over.
- [ ] At Healthchecks.io, use the button that sends a test message to your email address.

The dashboards are in Grafana in the folder `vps-builder`. **Change alerts and dashboards only in this repo,** because the next `bin/apply` puts them back.

### Look at an old day

After 14 days, Grafana forgets. If you did step 8 as well, the server also saves all logs and numbers next to the backups, for 13 months:

```sh
bin/archive ../my-servers web1 2027-01-15
zcat web1-2027-01-15.jsonl.gz | jq -r 'select(.app == "blog") | .time + " " + .text' | less
```

**Do this every 3 months** (M10), to know that it works before you need it. In these files, visitors' addresses are shortened, so they no longer lead to a person. The addresses of whoever logged in to the server, or tried to, stay complete.

## Bring data back

```sh
bin/restore ../my-servers web1 blog
```

This replaces all data of the app `blog` with the newest backup: its databases and its files. It shows the time of each copy and asks before it changes anything. The app is down meanwhile. If something fails, or the disk has too little room, the app gets the data back that it had before.

**Read the question before you type yes.** If it says `NO COPY` next to a database, that one will be empty afterwards.

| To | Do this |
|---|---|
| Go back to an older time | Add `--at "2026-12-29 14:00"`, in the server's time zone. It takes the last copy before that time |
| Look at the data from before | It stays on the server in `/srv/apps/blog/data-before-TIME`. It takes up disk space until you delete it |
| Keep the current data of a database that had no copy | After the restore, as root on the server, run `docker compose stop` in `/srv/apps/blog`. Rename `data/clickhouse` to something else, move `data-before-TIME/clickhouse` to `data/clickhouse`, then run `docker compose up -d` |
| Undo a restore | As root on the server, run `docker compose stop` in `/srv/apps/blog`, rename `data` to something else and `data-before-TIME` to `data`, then run `docker compose up -d` |
| See all copies | Run `sudo vps-backup list` on the server |

The databases of one app are copied a few seconds apart. After a restore, the newest entries in PostgreSQL can be missing in ClickHouse.

### After you lost a server

You lose what was entered after the last backup, which is about 20 minutes at most if the backups were running.

1. **Take the storage key away from the old server.** A server that you thought was lost can come back, and would then mix its old data into the backups. In Backblaze, open **Application Keys** and delete its key. Then make a new key for the same bucket: steps 2, 4 and 5 of part 8 above. Put its `key_id` and `key` in with `sops host_vars/web1/secrets.sops.yml`.
2. Rent a new server and follow "Move to a new server" below, without its first step.
3. When the new one works, delete the old one at the provider, even if it seems to be gone.

### After an attack

Whoever takes over the server can hide the backups, but not delete them. Backblaze deletes a hidden file after 30 days, so **bring them back within 30 days after they were hidden**. Signs of this are an email about a **strange login**, a failing `bin/verify`, or a `bin/apply` that says the backups have disappeared.

**To find out what happened,** look at the logs in Grafana, not on the server. Whoever took it over can change what is there, but not take back what it already sent.

1. Turn the server off in your provider's web console. Do not use it again: nobody can tell what else was changed on it.
2. In Backblaze, open **Application Keys** and delete the server's key.
3. Make a new bucket and a new key for it: steps 2, 3 and 4 of part 8 above. Do not do its step 5 yet, because the next step needs the login.
4. Make a key for the rescue, which stops working after a day. Then forget the login, with step 5 of part 8:

   ```sh
   uvx --from b2==5.0.4 b2 key create --duration 86400 rescue listBuckets,listFiles,readFiles,writeFiles
   ```

5. Install [rclone](https://rclone.org/install/) on your computer. Copy the old bucket to the new one, as it was before the attack. The time is in UTC. If you are not sure when it began, take an earlier time:

   ```sh
   export RCLONE_S3_PROVIDER=Other RCLONE_S3_NO_CHECK_BUCKET=true
   export RCLONE_S3_REGION=REGION RCLONE_S3_ENDPOINT=https://s3.REGION.backblazeb2.com
   export RCLONE_S3_ACCESS_KEY_ID=<rescue key_id>
   export RCLONE_S3_SECRET_ACCESS_KEY=<rescue key>
   rclone copy ":s3,version_at='2026-12-29T14:00:00Z':OLD_BUCKET" ":s3:NEW_BUCKET"
   ```

   Never write to the old bucket. As long as it is unchanged, you can try again with another time.

6. In `secrets.sops.yml`, change `url`, `key_id` and `key` to the new ones. **Keep `backup_password`,** because the old backups were made with it.
7. The attacker could read every secret on the server, so replace them all in the `.sops.yml` files: the token for images, `monitoring_server_token`, everything that belongs to its apps, and the server's WireGuard key:

   ```sh
   wg genkey > ~/wireguard-keys/server.key
   wg pubkey < ~/wireguard-keys/server.key
   ```

   The first line makes the new `wireguard_private_key`. The second prints its public key. **Put that as `PublicKey` in the tunnel of each device,** or nobody can log in to the new server.
8. Follow "Move to a new server" below, without its first step. Add `--at` to `bin/restore` if the attacker may have changed data before hiding the backups.
9. When the new server works, delete the old one at the provider. Keep the old bucket for a while, in case something is missing.

## Later changes

| To | Do this |
|---|---|
| Replace a password, key or token | See "Replace a secret" below |
| Add or change an app | Change its files in `apps/web1` and run `bin/apply ../my-servers --tags apps` |
| Remove an app | Delete its files and run the same. Its data stays in `/srv/apps/NAME/data` on the server until you delete it there |
| Rename an app | The server sees a new app with an empty database. Remove the old one first. Then, as root on the server, run `mv /srv/apps/OLD /srv/apps/NEW`, and add the app under its new name |
| Get a new version of `vps-builder` | Update that folder, then run `bin/apply ../my-servers` once **without** `--tags`, so that the server gets all of it |
| Go back to the version of an app from before | `bin/rollback ../my-servers web1 blog`. Add `b` for only that version of an A/B test. The data stays as it is |
| See which versions run | Run `sudo vps-deploy list` on the server |
| Change when an alert goes off | Change its file in `roles/grafana/files/alerts` and run `bin/apply ../my-servers --tags apps` |
| Add or remove a device or person | Change `group_vars/all.yml` and run `bin/apply`. A new person also needs a password hash |
| Change only who has access, quickly | `bin/apply ../my-servers --tags access` |
| Preview a change | `bin/apply ../my-servers --check --diff` |
| Log in as another person in the config | `VPS_LOGIN=bob bin/apply ../my-servers` |
| Move to a new server | See below |

### See how many visits it can take

We tried it on a virtual machine with 2 processors and 3 GB of memory. The app was small, had its own PostgreSQL and could use half a processor. Each visit was one page and one change in the database:

| Visits a second | 95 of 100 pages took less than | A change in the database took |
|---|---|---|
| 50 | 3 ms | 1 ms |
| 400 | 2 ms | 4 ms |
| 800 | 4 ms | 95 ms |

Every visit was answered. When another app on the same server used all the processor time it was allowed, this did not slow down its neighbour.

**Your numbers will be lower.** That machine ran on a fast laptop, rented processors are often slower, and a real page does more work than this one. So try it with your own app, before it has real visitors. [Vegeta](https://github.com/tsenart/vegeta/releases) asks for a page 50 times a second for a minute:

```
echo 'GET https://blog.example.com/healthz' | vegeta attack -rate=50 -duration=60s | vegeta report
```

Use a page that reads from the database instead of `/healthz`. In the answer, `Success` should be 100%. The fourth number of `Latencies` is the time that 95 of 100 pages stayed under, and should be below 300 ms. Go up in steps until it is not, and look at the dashboard to see what ran out first. Only do this to your own websites.

### Replace a secret

Do this when a secret may have leaked, or before it expires. **The order matters:** first the new one works, then you delete the old one where it was made. All files are in `my-servers`, and "run apps" means `bin/apply ../my-servers --tags apps`.

| Secret | Do this |
|---|---|
| Password of an app, database or private copy | `sops apps/web1/blog.sops.yml`, then run apps. Only the containers that use it restart |
| Token for private images | Make a new one as the second account, put it in with `sops host_vars/web1/secrets.sops.yml` and run apps. Then delete the old one on GitHub |
| Signing key of an app | Make a new pair as in [deploy-workflow](../deploy-workflow/README.md). Put the public half in the app's file and run apps. Then replace `SIGNING_KEY` on GitHub and release a new version. Until then `bin/verify` fails, because the old key signed what is running |
| Certificate for Cloudflare | Repeat "Only for `cloudflare`" in step 7, but run apps before you upload the new one. The websites are down in between |
| Tokens of Grafana | Make a new one as in step 10, but **in the same service account or policy**: Grafana lets only the account that set up the messages change where they go. Put it in with `sops group_vars/all.sops.yml` and run apps. When `bin/verify` passes, delete the old one there |
| Address at Healthchecks.io | Add a second check as in step 10, put its address in with `sops group_vars/all.sops.yml` and run apps. When `bin/verify` passes and the new check is green, delete the old one. Until then nobody would notice a silent Grafana |
| Key of the backup storage | Make a new one for the same bucket: steps 2, 4 and 5 of part 8. Put it in with `sops host_vars/web1/secrets.sops.yml` and run apps. Then delete the old one at Backblaze |
| Password of the backups | Go through part 8 again, with a new bucket, key and password. Then delete the old key at Backblaze. **Keep the old password as long as the old bucket:** the copies in it still need it. Delete both once you no longer want to go back that far |
| Your `sudo` password | Put the new hash in `host_vars/web1/secrets.sops.yml` and run `bin/apply ../my-servers`, typing the **old** password. It changes at the end of that run |
| Your SSH key, a WireGuard key, or the key that decrypts `my-servers` | See below |

### Replace a WireGuard key

To replace the SSH key of a device as well, see the next part instead.

1. Make a new key, as in step 3. The server's private key goes in with `sops host_vars/web1/secrets.sops.yml`. The public key of a device goes in `group_vars/all.yml`.
2. Run `bin/apply ../my-servers --tags access`. If it is the key of the server, or of the device you are on, the run **stops and says that it could not log in**. That is right, because your tunnel still has the old key.
3. Change the tunnel, then turn it off and on. The server's new public key is the `PublicKey` on **every** device. A device's own new private key is the `PrivateKey` on that device only.
4. Run the same again, right away. Until it is done, public SSH opens after 5 minutes, for keys only.

### Replace the key that decrypts `my-servers`

1. Make a new key and add it to the old one. It prints the public key:

   ```sh
   age-keygen >> ~/.config/sops/age/keys.txt
   ```

2. In `my-servers/.sops.yaml`, put the new public key in place of the old one. Then encrypt every file again:

   ```sh
   find . -name '*.sops.yml' -exec sops updatekeys --yes {} \; -exec sops rotate --in-place {} \;
   ```

3. Delete the old key from `keys.txt`: it is the first of the two. Check that `sops decrypt host_vars/web1/secrets.sops.yml` still works, then commit.
4. **Save a new offline copy** of `keys.txt` (S3).
5. If the old key may have leaked, also replace every other secret. Whoever has the key and an old copy of `my-servers` can still read what was in it.

### Replace your own SSH key

A run refuses to remove the key you are logged in with, so this takes two runs:

1. Add a new device to `group_vars/all.yml`, even if it is the same laptop. It needs the new SSH key, a new WireGuard key and a free tunnel address, because no two devices can share one.
2. Run `bin/apply`.
3. On the laptop, turn on a tunnel with the new WireGuard key and address. Check that `ssh -i NEW_KEY alice@10.90.0.1` works.
4. Remove the old device from `group_vars/all.yml` and run `bin/apply` again. If it says you are still logged in with the old key, take that key out of your SSH agent.

### Move to a new server

The new server gets the same WireGuard key, so **do the first two steps before running anything**. Otherwise the tunnel still leads to the old server, and `bin/apply` configures that one.

1. If the old server still works, make a last backup there and turn it off, so that nothing is entered in between. The websites are down from here on:

   ```sh
   sudo docker stop web-caddy-1
   sudo vps-backup copy
   ```

   Then turn it off in the provider's web console. **Do not turn it on again once the new server runs,** because it would mix its old data into the backups. Delete it when the new one works.
2. On each device, change `Endpoint` to the new server's address, then turn the tunnel off and on.
3. If the provider has a firewall, allow TCP 22 there until the run is done.
4. Change the address in `inventory.yml` and run `ssh-keygen -R web1`.
5. Run `bin/apply`. It starts the apps without data. It says that it found older backups and does not copy anything yet, so the empty databases cannot take their place.
6. Bring everything back with `bin/restore ../my-servers web1`. If there is an app whose old data you do not want, name the others instead, one command for each. For that app, run `bin/restore ../my-servers web1 blog --start-fresh`.
7. Point the websites to the new server: change the `A` and `AAAA` records of each domain.
8. Run `bin/verify`.

## If you cannot log in

1. If your provider has a firewall, allow TCP 22 there. Remove that rule again at the end.
2. Wait 5 minutes. When a change breaks the tunnel, the server opens public SSH again by itself, for keys only.
3. Run `bin/apply` again. It finds the public address by itself and closes public SSH when the tunnel works.
4. If that fails too, use the provider's web console and run `sudo ufw allow 22/tcp`.
