# Database and config backups: setup, restore, restore test

The production server is the Oracle Cloud VM `amphive-micro`
(`mqtt.amphive.app`, user `ubuntu`, stack folder `/home/ubuntu/amphive-relay`).

## What is copied where

Every night at 21:00 UTC (02:30 IST) `backup_db.sh` makes three files:

| File | Holds |
|------|-------|
| `amphive-<UTC time>.dump` | `pg_dump -Fc` of the `amphive` database (about 11 MB) |
| `config-<UTC time>.tar.gz` | `.env`, `ops.env`, `Caddyfile`, `docker-compose.relay.yml`, `fw-nginx/`, `config/` |
| `plug-photos-<UTC time>.tar.gz` | charger photos; made only when there are any |

The config archive holds secrets, and the **per-gateway broker password hashes
exist only on the server**: losing them means re-provisioning every fielded
device.

| Copy | Where | Kept |
|------|-------|------|
| On the server | `~/amphive-relay/backups/` (log: `~/amphive-relay/backup.log`) | newest 7 of each |
| Oracle Object Storage | private bucket `amphive-db-backups`, Mumbai, under `YYYY/MM/` | 30 days |
| The owner's laptop | `~/amphive-backups/`, outside any repo, this user only | newest 14 sets |

The server uploads through a write-only pre-authenticated link
(`BACKUP_UPLOAD_URL` in `ops.env`). The link cannot read, list or delete, so a
stolen link or a broken-into server cannot fetch or remove old backups. It can
add objects (and so fill the bucket), and could replace one whose exact name it
knows; the laptop copy does not depend on the bucket.

Everything stays inside Always Free (20 GB of object storage, 50,000 requests a
month): about 350 MB for 30 nights of database and config, plus 30 copies of the
photo archive. If photos grow past a few hundred MB, shorten the retention.

**Not in the backup:** firmware `.bin` files (the `firmware_images` volume; they
are public, so keep a copy of each release you upload, or rebuild it with the
signing key), the TLS certificates Caddy obtains (it gets new ones), Docker
images (they are built from this repo), and saans, the other app on the server
(its keys and image are on the owner's laptop).

## Setup

Do these in order. All commands are Git Bash, from the repo root.

1. **Bucket and upload link**, on the laptop that has the Oracle CLI:

   ```sh
   bash deploy/scripts/setup_backup_bucket.sh
   ```

   Keep the `BACKUP_UPLOAD_URL=...` line it prints. It is shown once. Note the
   expiry date it prints (one year); run the script again before then.

2. **Copy the scripts to the server** (strips Windows line endings):

   ```sh
   SSH=(ssh -i ~/.ssh/oci_amphive -o IdentitiesOnly=yes
        -o UserKnownHostsFile="$PWD/deploy/config/prod_known_hosts"
        -o StrictHostKeyChecking=yes -o ConnectTimeout=15 ubuntu@mqtt.amphive.app)
   for f in backup_db.sh check_backup_fresh.sh check_host_health.sh send_alert_mail.sh; do
     tr -d '\r' < "deploy/scripts/$f" | "${SSH[@]}" "cat > amphive-relay/$f && chmod 755 amphive-relay/$f"
   done
   tr -d '\r' < deploy/relay/ops.env.example |
     "${SSH[@]}" "umask 077; [ -e amphive-relay/ops.env ] || cat > amphive-relay/ops.env"
   ```

3. **Fill in `ops.env`** on the server (`"${SSH[@]}"` opens a shell there):

   ```sh
   cd ~/amphive-relay
   nano ops.env        # set ALERT_TO, and replace the empty BACKUP_UPLOAD_URL= line with the one from step 1
   chmod 600 ops.env
   ```

4. **Run it once**, as `ubuntu`, never with sudo:

   ```sh
   ./backup_db.sh; echo "exit $?"      # want: exit 0
   tail -n 15 backup.log               # "uploaded ..." for each file
   ```

   The config archive needs `fw-nginx/` in the stack folder. If the log says the
   archive is incomplete, move the web server's config there first
   (deploy/docs/oracle_server.md).

5. **Test the alert mail** (it uses the `SMTP_*` settings in `.env`):

   ```sh
   printf 'To: %s\nSubject: AmpHive test\n\nIt works.\n' you@example.com | ./send_alert_mail.sh
   MAX_AGE_HOURS=0 ./check_backup_fresh.sh      # mails ALERT_TO, exits 1
   ```

6. **Cron.** Install [the crontab](../relay/crontab) (backup at 21:00 UTC,
   freshness check at 01:00, health check every 5 minutes), from the laptop:

   ```sh
   "${SSH[@]}" crontab -l            # look first: this file replaces every line
   tr -d '\r' < deploy/relay/crontab | "${SSH[@]}" crontab -
   ```

   That also ends the stop-gap nightly dump from the move, which wrote to
   `~/backups`. `sync_server_files.sh --apply` installs the same file.

7. **Laptop copy**, on the laptop with the SSH key:

   ```powershell
   pwsh -File deploy\scripts\pull_backup.ps1
   ```

   Then schedule it daily with the one command in the script's header comment. It
   fails, with a message box in the scheduled run, when the newest dump is older
   than 26 hours, the config archive is missing or the file is not a dump.

## Is the backup running?

```sh
ls -l ~/amphive-relay/backups/LAST_SUCCESS    # mtime = last good upload; older than a day = broken
tail -n 15 ~/amphive-relay/backup.log
journalctl -t amphive-backup --since "2 days ago"   # guard refusals and unsent mail land here
ls -ld ~/amphive-relay/backup.log ~/amphive-relay/backups   # owner must be ubuntu, not root
```

## When an alert arrives

Alerts go to `ALERT_TO`. Fix the cause, run `./backup_db.sh` once by hand (as
`ubuntu`), and check for exit 0.

| Alert | Look at | Usual fix |
|-------|---------|-----------|
| `BACKUP FAILED (exit 1)` | the log tail in the mail | the `db` container is down (`sudo docker compose -f docker-compose.relay.yml ps`) or the disk is full (`df -h /`) |
| `BACKUP FAILED (exit 2)`, "upload attempt ... HTTP 404" or "401" | `ops.env` | the link expired or was deleted: run `setup_backup_bucket.sh` again and put the new line in `ops.env` |
| `BACKUP FAILED (exit 2)`, "BACKUP_UPLOAD_URL is not set" | `ops.env` | add the line (setup step 3) |
| `BACKUP FAILED (exit 2)`, "archive is incomplete" or "photos NOT backed up" | the tar messages above it in `backup.log` | a file or folder of the config archive is missing, or the backend is down |
| `BACKUP FAILED (exit 3)` | the message itself | something in the stack folder is owned by root (see the incident below) |
| `BACKUP FAILED (exit 4)` | `ls -la backups/` | the upload worked; fix the owner of `backups/` |
| `BACKUP MISSING or STALE` | `crontab -l`, `backup.log` | cron is not running the script, or every run fails |
| Laptop: `backup pull FAILED` | the message | as above; "could not list" means SSH or the server is down |

A failed upload never deletes anything: the local copy stays on the server.

## Restore

### Get the files

- Newest, on the server: `~/amphive-relay/backups/`.
- From the laptop copy: `~/amphive-backups/`, send with `scp` (same options as
  in setup step 2).
- From the bucket (30 days), on the laptop with the Oracle CLI (the upload link
  cannot read):

  ```sh
  OCI=~/.oci-cli-venv/Scripts/oci.exe
  "$OCI" os object list --bucket-name amphive-db-backups --prefix 2026/12/ --query 'data[].name'
  "$OCI" os object get --bucket-name amphive-db-backups --name 2026/12/<file> --file <file>
  ```

### Database (destructive)

Everything written since the dump is lost. Run `./backup_db.sh` first so the
present state is kept too. On the server, from `~/amphive-relay`:

```sh
DUMP=backups/amphive-<UTC time>.dump
DC="sudo docker compose -f docker-compose.relay.yml"
$DC stop backend
$DC exec -T db psql -U postgres -d postgres -c "DROP DATABASE amphive WITH (FORCE)" -c "CREATE DATABASE amphive"
$DC exec -T db pg_restore -U postgres -d amphive -1 --no-acl --no-owner < "$DUMP"
$DC start backend     # re-creates the amphive_app role and its grants
```

`-1` restores in one transaction, so it is all or nothing.

### Config files

```sh
sudo tar -xzpf backups/config-<UTC time>.tar.gz -C ~/amphive-relay    # keeps the file owners
sudo docker compose -f docker-compose.relay.yml up -d --force-recreate mqtt caddy
```

To take one file only, extract into an empty folder and copy it from there.

### Charger photos

```sh
sudo docker exec -i amphive-relay-backend-1 tar -xzf - -C /app/data/plug-photos < backups/plug-photos-<UTC time>.tar.gz
```

On a new volume, give it to the backend's user first:

```sh
sudo chown 10001:10001 "$(sudo docker volume inspect -f '{{.Mountpoint}}' amphive-relay_plug_photos)"
```

### The whole server is gone

1. Create a new VM and the stack folder (deploy/docs/oracle_server.md).
2. Extract the newest config archive into it, as above.
3. Build the images on a laptop and load them (never build on the server).
4. Start `db`, restore the database, then start the rest.
5. Restore the photos, and copy the firmware `.bin` files back into the
   `firmware_images` volume.
6. Point `mqtt`, `fw`, `amphive.app` and `cpo` at the new address, commit the new
   host keys to `deploy/config/prod_known_hosts`, and redo setup steps 2 and 6.

## Restore test (every quarter)

On the server, from `~/amphive-relay`. It uses a second database and does not
touch the live one.

```sh
DUMP=$(ls -1t backups/amphive-*.dump | head -1)
DC="sudo docker compose -f docker-compose.relay.yml exec -T db"
$DC createdb -U postgres amphive_restore_test
$DC pg_restore -U postgres -d amphive_restore_test --no-acl --no-owner < "$DUMP"   # exit 0
for t in users gateways plugs charging_sessions ledger_transactions telemetry_readings; do
  for d in amphive amphive_restore_test; do
    echo "$t $d $($DC psql -U postgres -d "$d" -tAc "SELECT count(*) FROM $t")"
  done
done   # the pairs match; telemetry may differ by what arrived after the dump
$DC dropdb -U postgres amphive_restore_test
```

Also run `tar -tzf` on the newest config archive and check that `.env` and
`config/mosquitto_passwd` are listed.

## Incident 2026-10-20: 45 days without a backup

This happened on the earlier Google Cloud server. The lesson still applies.

**What happened.** On 2026-09-04 the script was test-run by hand as
`sudo ./backup_db.sh`. That run worked, but it created `backup.log` and
`backups/` owned by **root**. The nightly cron runs as the normal user, so from
then on every run died in under a second: it could neither append to its log nor
write a dump. Cron mailed the error to the user, that mail bounced because the VM
had no local mailbox, and nothing else was watching. **No backup was taken for 45
days.**

**So it cannot fail silently again:**

- `backup_db.sh` refuses to run as root (exit 3). It uses `sudo` itself for the
  steps that need it.
- If `backups/` or `backup.log` is not writable it exits 3 and says so on stderr
  and in syslog, not only in the log file that may be the broken one.
- Every non-zero exit mails the operator, `check_backup_fresh.sh` mails when no
  run has succeeded for 26 hours, and the laptop pull fails on an old dump.

Run it by hand only as `ubuntu`: `~/amphive-relay/backup_db.sh`. If a sudo run
happened anyway:

```sh
sudo chown -R "$USER": ~/amphive-relay/backups ~/amphive-relay/backup.log
```

## Tests

`bash deploy/scripts/test_backup_alerts.sh` runs `backup_db.sh`,
`check_backup_fresh.sh` and `send_alert_mail.sh` locally with stand-ins for
docker, curl and sendmail (no server, no network).
