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
| `host_vars/web1/main.yml` | The server's time zone. Updates and restarts happen there between 02:00 and 05:00 |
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
- [ ] **Provider's firewall (N2):** if there is one, deny all inbound traffic except TCP 80, TCP 443 and UDP 51820. Some providers allow whatever no rule matches, so make the last rule deny everything. Many cover only IPv4. **This also blocks the way back in when the tunnel breaks**, so remember where to allow TCP 22 for a moment.
- [ ] **Offline key copy (S3):** open the copy of `keys.txt` and compare it with the original.

## Later changes

| To | Do this |
|---|---|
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
