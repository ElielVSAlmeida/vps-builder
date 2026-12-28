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

## 7. Put an app on it

The server is ready for apps after step 5, but runs none yet. **Do not put real user data on it before backups exist.** They are not built yet.

[app-guide.md](app-guide.md) tells how to prepare the app and describe it in `my-servers`. Before the first one, choose how visitors reach your websites, with `web_mode` in `host_vars/web1/main.yml`:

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

## Later changes

| To | Do this |
|---|---|
| Replace the token for private images | Make a new one as the second account, put it in with `sops host_vars/web1/secrets.sops.yml`, run `bin/apply ../my-servers --tags apps`, then delete the old one on GitHub |
| Add or change an app | Change its files in `apps/web1` and run `bin/apply ../my-servers --tags apps` |
| Remove an app | Delete its files and run the same. Its data stays in `/srv/apps/NAME/data` on the server until you delete it there |
| Rename an app | The server sees a new app with an empty database. Remove the old one first. Then, as root on the server, run `mv /srv/apps/OLD /srv/apps/NEW`, and add the app under its new name |
| Get a new version of `vps-builder` | Update that folder, then run `bin/apply ../my-servers` once **without** `--tags`, so that the server gets all of it |
| Change the password of an app or database | `sops apps/web1/blog.sops.yml`, then run the same. Only the containers that use it restart |
| Add or remove a device or person | Change `group_vars/all.yml` and run `bin/apply`. A new person also needs a password hash |
| Replace your own SSH key | See below |
| Change your `sudo` password | Put the new hash in `secrets.sops.yml` and run `bin/apply`, typing the **old** password. It changes at the end of that run |
| Change only who has access, quickly | `bin/apply ../my-servers --tags access` |
| Preview a change | `bin/apply ../my-servers --check --diff` |
| Log in as another person in the config | `VPS_LOGIN=bob bin/apply ../my-servers` |
| Move to a new server | See below |

### Replace your own SSH key

A run refuses to remove the key you are logged in with, so this takes two runs:

1. Add a new device to `group_vars/all.yml`, even if it is the same laptop. It needs the new SSH key, a new WireGuard key and a free tunnel address, because no two devices can share one.
2. Run `bin/apply`.
3. On the laptop, turn on a tunnel with the new WireGuard key and address. Check that `ssh -i NEW_KEY alice@10.90.0.1` works.
4. Remove the old device from `group_vars/all.yml` and run `bin/apply` again. If it says you are still logged in with the old key, take that key out of your SSH agent.

### Move to a new server

The new server gets the same WireGuard key, so **do the first step before running anything**. Otherwise the tunnel still leads to the old server, and `bin/apply` configures that one.

1. On each device, change `Endpoint` to the new server's address, then turn the tunnel off and on.
2. If the provider has a firewall, allow TCP 22 there until the run is done.
3. Change the address in `inventory.yml` and run `ssh-keygen -R web1`.
4. Run `bin/apply`, then `bin/verify`.

## If you cannot log in

1. If your provider has a firewall, allow TCP 22 there. Remove that rule again at the end.
2. Wait 5 minutes. When a change breaks the tunnel, the server opens public SSH again by itself, for keys only.
3. Run `bin/apply` again. It finds the public address by itself and closes public SSH when the tunnel works.
4. If that fails too, use the provider's web console and run `sudo ufw allow 22/tcp`.
