#!/usr/bin/env bash
# =============================================================================
# AmpHive nightly backup: database dump, config archive and photo archive,
# uploaded to the Oracle Object Storage bucket amphive-db-backups.
#
# Runs on the prod server, from the folder it is installed in (the stack
# folder, /home/ubuntu/amphive-relay). Settings come from ops.env beside it
# (see deploy/relay/ops.env.example).
# Cron: 0 21 * * * (21:00 UTC = 02:30 IST) in the NORMAL user's crontab; the
# script calls sudo itself where it needs root. NEVER run it with sudo (see
# the guard below). Setup, restore, the restore test and the 2026-10-20
# incident: deploy/docs/db_backup_restore.md.
#
# Exit codes: 0 ok | 1 no DB container / pg_dump failed | 2 upload failed, no
# upload link set, or the config or photo archive is missing (local copies
# kept) | 3 refused by the guard below (nothing done) | 4 backup uploaded, but
# the LAST_SUCCESS marker could not be updated.
#
# Design:
#   - pg_dump -Fc (custom format): compressed, supports selective pg_restore.
#   - Config archive: .env, ops.env, Caddyfile, compose file, fw-nginx/ and
#     config/ (mosquitto passwd/ACL: the per-gateway password hashes exist ONLY
#     on the server; and broker TLS certs). Contains secrets: the bucket is
#     private.
#   - Photo archive: charger photos, read through the backend container. No
#     photos yet is fine.
#   - Local copies: the newest 7 of each in ./backups, so backups exist even if
#     the upload path is down. Bucket retention is a lifecycle rule, not this
#     script's job (deploy/scripts/setup_backup_bucket.sh).
#   - Upload is a plain PUT to a write-only link (BACKUP_UPLOAD_URL), which
#     cannot read or delete. Whoever has the link can fill the bucket, so it is
#     never printed or logged, and it reaches curl on stdin, not as an argument.
# =============================================================================
set -uo pipefail
umask 077   # the archives hold secrets

DIR="$(cd "$(dirname "$0")" && pwd)"
LOCAL="$DIR/backups"
LOG="$DIR/backup.log"
TS=$(date -u +%Y%m%d-%H%M%S)
MONTH="${TS:0:4}/${TS:4:2}"

# env_value FILE KEY: the last KEY= line, without CR or surrounding quotes.
# The file is read, never sourced.
env_value() {
    sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n 1 | tr -d '\r' \
        | sed -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}
UPLOAD_URL=$(env_value "$DIR/ops.env" BACKUP_UPLOAD_URL)

# Failure alert (2026-11-15): any non-zero exit mails the operator, naming the
# step that was running plus the tail of the log, so a broken backup no longer
# waits for someone to look. SENDMAIL is overridable for tests; without a host
# sendmail it is send_alert_mail.sh beside this script. A mail failure never
# changes the exit code. check_backup_fresh.sh (daily cron) is the second net
# for "the cron itself did not run".
ALERT_TO="${ALERT_TO:-$(env_value "$DIR/ops.env" ALERT_TO)}"
ALERT_TO="${ALERT_TO:-$(env_value "$DIR/.env" OPERATOR_ALERT_EMAIL)}"
ALERT_TO="${ALERT_TO:-support@amphive.app}"
if [ -z "${SENDMAIL:-}" ]; then
    SENDMAIL=/usr/sbin/sendmail
    [ -x "$SENDMAIL" ] || SENDMAIL="$DIR/send_alert_mail.sh"
fi
STEP="startup guard"
alert_on_exit() {
    local rc=$? err
    [ "$rc" -eq 0 ] && return 0
    err=$({
        echo "To: $ALERT_TO"
        echo "Subject: [AmpHive] BACKUP FAILED (exit $rc) at step: $STEP"
        echo
        echo "backup_db.sh on $(hostname) exited $rc during step: $STEP"
        echo "Exit codes: 1 no DB container/pg_dump | 2 upload failed, no upload link or an archive missing | 3 guard | 4 marker not updated"
        echo
        echo "Last lines of $LOG:"
        tail -n 20 "$LOG" 2>/dev/null || echo "(log unreadable)"
    } | "$SENDMAIL" -t 2>&1 >/dev/null) && return 0
    echo "backup_db.sh: WARN: the alert mail was not sent: $err" >&2
    logger -t amphive-backup -p user.err "WARN: the alert mail was not sent: $err" 2>/dev/null || true
    { echo "[$(date -u '+%F %T')] WARN: the alert mail was not sent: $err" >> "$LOG"; } 2>/dev/null || true
}
trap alert_on_exit EXIT

# Guard (2026-10-20 incident): a manual `sudo ./backup_db.sh` on 2026-09-04
# left backup.log and backups/ owned by root. Every nightly cron run (as the
# normal user) then died in under a second, its only output was a cron mail
# that bounced (no local mailbox), and no backup was taken for 45 days. So:
# refuse to run as root, and fail LOUDLY when the log/backup paths are not
# writable, on stderr and in syslog (`journalctl -t amphive-backup`), because
# backup.log is exactly what may be unwritable.
guard_fail() {
    echo "backup_db.sh: ERROR: $1 NO BACKUP TAKEN." >&2
    logger -t amphive-backup -p user.err "ERROR: $1 NO BACKUP TAKEN." 2>/dev/null || true
    exit 3
}
ME=$(id -un)
[ "$(id -u)" -ne 0 ] || guard_fail "refusing to run as root - never run this script with sudo (it uses sudo itself where needed, and a root run leaves root-owned files that break the nightly cron)."
mkdir -p "$LOCAL" 2>/dev/null
{ [ -d "$LOCAL" ] && [ -w "$LOCAL" ]; } \
    || guard_fail "cannot write $LOCAL as $ME - owned by root? never run this script with sudo (fix: sudo chown -R $ME: $LOCAL $LOG)."
( : >> "$LOG" ) 2>/dev/null \
    || guard_fail "cannot write $LOG as $ME - owned by root? never run this script with sudo (fix: sudo chown $ME: $LOG)."

log() { echo "[$(date -u '+%F %T')] $*" >> "$LOG"; }

# NOT fatal: LAST_SUCCESS is only a freshness marker, and step 6 replaces it
# by rename, which needs only the directory (checked above). So a marker left
# root-owned by a sudo run is repaired by the next good run instead of
# costing a backup.
if [ -e "$LOCAL/LAST_SUCCESS" ] && [ ! -w "$LOCAL/LAST_SUCCESS" ]; then
    echo "backup_db.sh: WARN: $LOCAL/LAST_SUCCESS is not writable by $ME (root-owned?); a good run replaces it." >&2
    log "WARN: LAST_SUCCESS not writable by $ME (root-owned?); a good run replaces it"
fi

# find_container SERVICE NAME...: the running container of a compose service.
# The name is RESOLVED, not hardcoded: the server runs compose-default names
# (amphive-relay-db-1) while the repo compose file sets `container_name:
# amphive-db`, and a wrong literal would fail EVERY NIGHT. Match on the compose
# service label, which is stable under both, and fall back to the given names.
find_container() {
    local found candidate
    found=$(sudo docker ps --filter "label=com.docker.compose.service=$1" \
                           --format '{{.Names}}' | head -1)
    shift
    if [ -z "$found" ]; then
        for candidate in "$@"; do
            if grep -qx "$candidate" <<< "$(sudo docker ps --format '{{.Names}}')"; then
                found="$candidate"; break
            fi
        done
    fi
    echo "$found"
}

# 1) Logical dump out of the running container.
STEP="1 find DB container / pg_dump"
DB_CONTAINER=$(find_container db amphive-relay-db-1 amphive-db)
if [ -z "$DB_CONTAINER" ]; then
    log "ERROR: no running Postgres container found (looked for the compose 'db' service, amphive-relay-db-1, amphive-db) - NO BACKUP TAKEN"
    exit 1
fi
log "using db container: $DB_CONTAINER"

# The redirects below are deliberately this user's, not root's: the archives must
# stay ours to upload and prune.
# shellcheck disable=SC2024
if sudo docker exec "$DB_CONTAINER" pg_dump -U postgres -Fc amphive > "$LOCAL/amphive-$TS.dump" 2>>"$LOG"; then
    log "pg_dump OK: amphive-$TS.dump ($(du -h "$LOCAL/amphive-$TS.dump" | cut -f1))"
else
    log "ERROR: pg_dump failed"
    rm -f "$LOCAL/amphive-$TS.dump"
    exit 1
fi

# A missing archive does not stop the run: what exists still uploads, and the
# run ends with exit 2 so the alert goes out.
INCOMPLETE=0

# 2) Config archive (config/ holds root/1883-owned mosquitto files).
STEP="2 config archive"
if sudo tar -czf "$LOCAL/config-$TS.tar.gz" -C "$DIR" \
        .env ops.env Caddyfile docker-compose.relay.yml fw-nginx config 2>>"$LOG"; then
    log "config archive OK"
else
    log "ERROR: config archive is incomplete (tar messages above)"
    INCOMPLETE=1
fi
sudo chown "$(id -u):$(id -g)" "$LOCAL/config-$TS.tar.gz" 2>>"$LOG"

# 3) Charger photos, read through the backend container. A missing or empty
# folder means there is nothing to back up.
STEP="3 photo archive"
PHOTOS=/app/data/plug-photos
BACKEND=$(find_container backend amphive-relay-backend-1 amphive-backend)
# shellcheck disable=SC2024
if [ -z "$BACKEND" ]; then
    log "ERROR: no running backend container - photos NOT backed up"
    INCOMPLETE=1
elif ! NAMES=$(sudo docker exec "$BACKEND" sh -c "[ ! -d $PHOTOS ] || ls -A $PHOTOS" 2>>"$LOG"); then
    log "ERROR: cannot list $PHOTOS in $BACKEND - photos NOT backed up"
    INCOMPLETE=1
elif [ -z "$NAMES" ]; then
    log "no charger photos to back up"
elif sudo docker exec "$BACKEND" tar -czf - -C "$PHOTOS" . > "$LOCAL/plug-photos-$TS.tar.gz" 2>>"$LOG"; then
    log "photo archive OK"
else
    log "ERROR: photo archive failed"
    rm -f "$LOCAL/plug-photos-$TS.tar.gz"
    INCOMPLETE=1
fi

# 4) Upload, organized by year/month.
STEP="4 upload"
# upload FILE: PUT it to <link>YYYY/MM/<name>, three tries. The link goes to
# curl on stdin (-K -), so ps never shows it. curl's own messages are dropped so
# that it cannot reach the log either; the exit code and HTTP status say why.
upload() {
    local name attempt code rc
    name=$(basename "$1")
    for attempt in 1 2 3; do
        code=$(printf 'url = "%s"\n' "$UPLOAD_URL$MONTH/$name" \
               | curl -s -f -K - -T "$1" -o /dev/null -w '%{http_code}' \
                      --connect-timeout 20 --max-time 900 2>/dev/null)
        rc=$?
        [ "$rc" -eq 0 ] && [[ $code == 2* ]] && return 0
        log "upload attempt $attempt of 3 for $name failed (curl exit $rc, HTTP $code)"
        [ "$attempt" -eq 3 ] || sleep 30
    done
    return 1
}
UPLOAD_OK=1
if [ -z "$UPLOAD_URL" ]; then
    log "ERROR: BACKUP_UPLOAD_URL is not set in $DIR/ops.env - nothing uploaded (local copies kept)"
    UPLOAD_OK=0
else
    for f in "$LOCAL/amphive-$TS.dump" "$LOCAL/config-$TS.tar.gz" "$LOCAL/plug-photos-$TS.tar.gz"; do
        [ -f "$f" ] || continue
        if upload "$f"; then
            log "uploaded $(basename "$f")"
        else
            log "ERROR: upload failed for $(basename "$f") (local copy kept)"
            UPLOAD_OK=0
        fi
    done
fi

# 5) Local retention: keep the newest 7 of each.
for pattern in 'amphive-*.dump' 'config-*.tar.gz' 'plug-photos-*.tar.gz'; do
    # shellcheck disable=SC2012,SC2086  # our own file names; the glob must expand
    ls -1t "$LOCAL"/$pattern 2>/dev/null | tail -n +8 | xargs -r rm -f
done
# Photo archives also go by age: when the last photo is deleted no newer archive
# pushes them out, and deleted photos must be gone within 30 days.
find "$LOCAL" -maxdepth 1 -name 'plug-photos-*.tar.gz' -mtime +28 -delete

if [ "$UPLOAD_OK" = 1 ] && [ "$INCOMPLETE" = 0 ]; then
    log "backup complete"
    STEP="6 update LAST_SUCCESS marker"
    # 6) Freshness marker. The cron only writes to backup.log, so a silently
    # failing backup is invisible until the day someone needs a restore. This
    # file's MTIME is the last KNOWN-GOOD upload, so a stale backup is one
    # `ls -l` away instead of a log archaeology exercise:
    #   ls -l ~/amphive-relay/backups/LAST_SUCCESS
    # (Failures mail ALERT_TO via the EXIT trap above; a cron that never ran
    # at all is caught by check_backup_fresh.sh.)
    # Written to a temp file and RENAMED into place: a plain
    # `date > LAST_SUCCESS` fails on a root-owned marker, a rename does not.
    if ! { date -u +%Y-%m-%dT%H:%M:%SZ > "$LOCAL/LAST_SUCCESS.tmp" \
           && mv -f "$LOCAL/LAST_SUCCESS.tmp" "$LOCAL/LAST_SUCCESS"; }; then
        log "WARN: backup uploaded, but LAST_SUCCESS could not be updated"
        echo "backup_db.sh: WARN: backup uploaded, but $LOCAL/LAST_SUCCESS could not be updated." >&2
        exit 4
    fi
else
    log "backup complete WITH ERRORS"
    exit 2
fi
