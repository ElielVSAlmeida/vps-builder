# Set up a server

This turns a freshly rented Ubuntu 26.04 server into one that only you can log in to, through a WireGuard tunnel. Plan for about an hour the first time; most of it is preparation.

`bin/apply` never changes your own computer. You install WireGuard there yourself.

## 1. Prepare your computer

1. Follow "Set up a clone" in the [README](../README.md).
2. Install [WireGuard](https://www.wireguard.com/install/).
3. In this repo's folder, make the pinned tools available in your terminal:

   ```sh
   export PATH="$PWD/.tools:$PATH"
   ```

4. Create an SSH key if you have none, with `ssh-keygen -t ed25519`. **Give its `.pub` file to your provider when you rent the server.** `bin/apply` logs in with a key and never with a password.

## 2. Create your private config repo

It holds your servers, people and encrypted secrets. Keep it private forever.

1. Copy the example next to this repo:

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

| File | What to change |
|---|---|
| `inventory.yml` | The server's public addresses. `provider_user` is the account your provider gave you, often `ubuntu` or `root` |
| `group_vars/all.yml` | Your name and devices, with their public keys |
| `host_vars/web1/main.yml` | The server's time zone. Updates and restarts happen there between 02:00 and 05:00 |
| `host_vars/web1/secrets.sops.yml` | The server's WireGuard key and your password hash |

Where the values come from:

| Value | Command |
|---|---|
| `ssh_key` | The `.pub` file of the key from step 1 |
| `wireguard_public_key` of a device | `wg genkey \| tee laptop.key \| wg pubkey` prints it. `laptop.key` stays on the device |
| `wireguard_private_key` of the server | `wg genkey`. Note its public key too: `echo KEY \| wg pubkey` |
| `people_password_hashes` | `openssl passwd -6`, which asks for a password. Use a long one from a password manager: it is for `sudo` and the web console |

Then encrypt the secrets and check the result:

```sh
cd ../my-servers
sops encrypt --in-place host_vars/web1/secrets.sops.yml
./check-secrets
```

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

From this repo's folder:

```sh
bin/apply ../my-servers
```

It asks for your `sudo` password, the one you made the hash from. The first run takes 5 to 10 minutes. If it stops, read the message, fix the cause and run it again: it continues safely, and public SSH closes only after a login through the tunnel has worked.

Then check the server from outside, on a computer that is not on the server's network:

```sh
bin/verify ../my-servers
```

If your internet connection has no IPv6, that scan cannot run and counts as a failure. Run it from somewhere else with `--scan-through "ssh other-computer"`, or accept the gap with `--accept-no-ipv6-scan`.

## 6. Check by hand

`bin/verify` cannot test these:

- [ ] **Web console (A6):** log in once through your provider's web console with your name and `sudo` password. It is the way in when everything else fails.
- [ ] **Provider's firewall (N2):** if there is one, deny all inbound traffic except TCP 80, TCP 443 and UDP 51820. Some providers allow whatever no rule matches, so make the last rule deny everything. Many cover only IPv4.
- [ ] **Offline key copy (S3):** open the copy of `keys.txt` and compare it with the original.

## Later changes

| To | Do this |
|---|---|
| Add or remove a device or person | Change `group_vars/all.yml` and run `bin/apply`. A new person also needs a password hash |
| Replace your own SSH key | Add the new key as another device and run `bin/apply`. Log in with it, then remove the old one and run it again. It refuses to remove the key you are logged in with |
| Change your `sudo` password | Put the new hash in `secrets.sops.yml` and run `bin/apply`, typing the **old** password. It changes at the end of that run |
| Change only who has access, quickly | `bin/apply ../my-servers --tags access` |
| Preview a change | `bin/apply ../my-servers --check --diff` |
| Log in as another person in the config | `VPS_LOGIN=bob bin/apply ../my-servers` |
| Move to a new server | Change its address in `inventory.yml`, run `ssh-keygen -R web1`, then `bin/apply`. Your devices keep working, because the server keeps its WireGuard key; only their `Endpoint` changes |

## If you cannot log in

1. Wait 5 minutes. When a change breaks the tunnel, the server opens public SSH again by itself, for keys only.
2. Run `bin/apply` again. It finds the public address by itself and closes public SSH when the tunnel works.
3. If that fails too, use the provider's web console and run `sudo ufw allow 22/tcp`.
