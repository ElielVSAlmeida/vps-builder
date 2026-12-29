# Design: Backups and recovery (phase 3, first half)

Status: **approved** on 2026-12-29 · the risky parts are tried, see "Tried on the test server"

Covers B1 to B6 and the backup part of S3 of [the PRD](../../PRD.md). Deploys (P1 to P7, C5, C6) get their own design after this one, because P6 needs a working backup before each deploy, and because real user data may only arrive once backups work.

## Intent

If the server is lost, hacked or a person deletes the wrong thing, every app comes back with at most one hour of data missing, and a new server is running within an hour. Nobody has to remember to do anything for that.

**Not in this half:** automatic deploys, signed images, alerts when a backup fails (phase 4). Until then `bin/verify` tells.

**It has failed if** a backup exists but cannot be restored, a new adaptor can be added without a backup, or someone who controls the server can destroy the backups for good.

## What the operator does

1. Once: creates a storage bucket at Backblaze B2 with one rule, which deletes files 30 days after they were hidden, and a key for that bucket that cannot delete. The setup guide has the steps.
2. Puts the key and a new backup password in the server's encrypted file, runs `bin/apply`, and adds the password to the offline copy (S3). **Without that password nobody can read the backups.**
3. To bring back one app: `bin/restore ../my-servers web1 blog`, with a time if the newest copy is not the right one.
4. To rebuild a lost server: rent a new one, change its address in `inventory.yml`, run `bin/apply`, then `bin/restore ../my-servers web1` for all apps, and point the domains to it.

## How it works

### What is copied (B1)

Every 20 minutes a timer on the server copies, for each app:

- the folders under `writable`, and
- every database, through its own backup command. Copying the files of a running database can give a copy that does not start.

Each app is copied on its own, so one broken app does not stop the others. If any part fails, the run counts as failed. Runs have a low priority, never overlap, and are stopped after 15 minutes: if the storage refuses the server, restic otherwise keeps trying for minutes without saying anything.

restic also saves a copy when it could not read every file. The server therefore remembers its last complete copy of each part, and `verify` goes by that one too.

### A new setting in every adaptor

An adaptor describes three more things: how to make a copy, how to load it into an empty database, and how to see that the loaded data is really there. A repo test refuses an adaptor without them, so a new kind of database cannot be forgotten. The rest of the project still never names one.

| Adaptor | Copy | Note |
|---|---|---|
| `postgres` | `pg_dump` | Straight into the backup tool, so no copy lies on the disk. It covers the database `app` only, so the copy fails if there are tables or users anywhere else |
| `redis` | A snapshot that `redis-cli` asks for | Into a file in its data folder first, deleted right after. Through a pipe it gets 40 extra bytes at the end, and then Redis refuses to load it |
| `clickhouse` | ClickHouse's own `BACKUP` command | Into a folder in its data folder first, deleted right after. For that moment it takes as much disk space as the data |

### Where it goes (B2, B3)

[restic](https://restic.net) encrypts everything on the server and sends only what changed. It comes from Ubuntu's own packages, so security updates arrive at night. Each server has its own bucket, key and password, so one hacked server cannot read the backups of another.

**The key can hide files, but not delete them.** At Backblaze, [removing a file by name only hides it](https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys); deleting it for good needs a right that this key lacks. The bucket's rule deletes a file 30 days after it was **hidden**, and the key cannot change that rule either.

**The 30 days are not the age of a backup.** A file that nobody hides stays for as long as a copy needs it. The rule must never go by the age of a file: new copies reuse files from old ones, so that would break them all. The setup guide names the exact setting, and the restore test every month would notice a wrong one.

### Cleaning up (B3, B4): a change to the PRD

B3 says that old backups are removed every month from the operator's computer. **Instead, the server does it once a week** (approved by the owner on 2026-12-28; the PRD changes together with this design), because its cleanup only hides files too. The protection is the same: whoever takes over the server can hide backups in both cases, and in both cases they can be brought back for 30 days. What goes away is a monthly chore, and a second key that could really delete.

**12 monthly copies are new** (approved by the owner on 2026-12-29). With only 24 hourly, 7 daily and 4 weekly ones, the oldest copy was four weeks old, and a mistake that nobody noticed for longer was in all of them. They need little space, because unchanged data is stored once. The price is that personal data someone asked to delete stays in old copies for up to about 13 months, which belongs in the privacy policy of each app.

Copies are chosen by age and not by number, because [restic warns](https://restic.readthedocs.io/en/stable/060_forget.html#security-considerations-in-append-only-mode) that an attacker can otherwise push out the good copies with empty ones.

### Restoring

`bin/restore` stops the app, moves its current data aside, loads the copy, checks it, starts the app and asks its health address. The old data stays in a folder next to it until the operator deletes it, so a restore of the wrong copy can be undone. When loading fails, the old data comes back by itself. When only the health address does not answer, the restored data stays, because an older copy can need a step of the app's own first.

It checks for enough free disk space before it moves anything. A database without any copy does not keep the others from coming back: the question names it, and it starts empty. An app whose restore was cut off halfway is not started by `bin/apply` until the restore was repeated.

**A new server never overwrites the backups of a lost one.** It starts with empty databases, and copies of those would become the newest. So it does not copy an app that has backups from another server until the operator restores them or says to start fresh. The same goes for an app whose restore was cut off halfway. The guide has the operator delete the lost server's key first, because a server that comes back would write into the same bucket.

**After an attack that hid the backups,** the server's own key cannot see them any more. The operator makes a temporary key in the Backblaze account and copies the bucket as it was before the attack to a new one, with one `rclone` command. The guide has the steps, and a test runs the same command.

### Proving that it can be restored (B5, B6)

Once a month, at night, the server takes the newest copy of each app from the storage, loads it into a throwaway database without a network, and checks it. It does this one database at a time, to need little memory.

The tests rebuild a lost server from its backups and time it.

### What `verify` checks

| ID | Check |
|---|---|
| B1 | The newest complete copy of every app is less than 45 minutes old |
| B2 | The copies are in the bucket, and cannot be read without the password |
| B3 | The server's key tries to delete one test file for good, and is refused |
| B4 | There are copies from earlier days, as many as the server's age allows |
| B5 | The last restore test is less than 35 days old and passed |

## Approaches considered

**Copying databases**

- **Each database's own command (chosen).** Always gives a copy that works, and it can be loaded into a newer version. A large database is read completely every 20 minutes.
- **Continuous copying of every change.** Loses seconds instead of up to an hour, but each database needs a different and more complicated tool.
- **Stopping the app to copy its files.** Simple, but it would be down 72 times a day.

**Protecting the copies**

- **A key that cannot delete, and a 30-day rule (chosen).** Nothing more to run.
- **Object Lock, where the storage refuses to delete anything for a set time.** Also protects against a stolen main account key. Can be added later without changing the server.
- **A second server that fetches the backups.** Strongest, but costs another server.

**Backup tool**

- **restic (chosen).** One program, encrypts by default, in Ubuntu, and also restores without this project.
- **BorgBackup.** Just as good, but it needs a server on the other side instead of plain storage.

## Proof

The second test machine plays the storage provider with [Versity S3 Gateway](https://github.com/versity/versitygw), which keeps hidden versions like Backblaze does. (MinIO, the usual choice for this, is [archived](https://github.com/minio/minio).) The tests lose data on purpose and bring it back: one app, a whole server, and a bucket whose files were all hidden by an attacker.

**Needs a real account:** Backblaze itself, its 30-day rule and the exact rights of its key. These go on the setup checklist.

## Tried on the test server

Done on 2026-12-28 with restic 0.18.1 from Ubuntu, 1 million rows in PostgreSQL, 3 million in ClickHouse and 50,000 keys in Redis:

- [x] **A key that cannot delete is enough.** Copying, cleaning up and restic's own check all work with it. Deleting a file for good is refused.
- [x] **An attack can be undone.** With the server's key, every file was hidden. With the owner's key, the bucket came back as it was a moment before, and restic found no errors.
- [x] **Copies made in the middle of writing are complete in themselves.** All three were copied while something wrote to them, fetched from the storage and loaded into new containers without a network. Entries that belong together were all there, and none was cut in half. Redis needed the change in the table above.
- [x] **A copy that fails leaves nothing behind** that looks like a backup.
- [x] **ClickHouse needs extra disk space** for a moment, as much as its data.
- [x] **One run took 22 seconds** and up to 130 MB of memory. Later copies are quicker: 3 seconds instead of 9 for PostgreSQL.

## Risks

- **An attack nobody notices for 30 days** can cost all backups. Alerts come in phase 4; until then, run `bin/verify` every week.
- **The databases of one app are copied a few seconds apart.** Each copy is right in itself, but an entry in PostgreSQL can be missing in ClickHouse after a restore. An app that needs both to agree has to be able to fill ClickHouse again from PostgreSQL.
- **SQLite files under `writable`** can be copied in the middle of a change, and then the copy is broken. They are not supported: the app guide says to use `postgres` instead, and the owner will move their apps to it.
- **A ClickHouse database larger than the free disk space** cannot be copied. The run fails before it fills the disk, and says so.
- **Large databases** make each run longer than 20 minutes at some point. `verify` fails then, and continuous copying becomes the better choice.

## Left to the builder

Names of roles and timers, folder layout in the bucket, wording of messages, and how the restore test cleans up after itself.
