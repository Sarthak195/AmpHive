#!/usr/bin/env bash
# =============================================================================
# AmpHive backup freshness check: mail the operator when the nightly backup did
# not run or did not succeed. backup_db.sh mails on its own failures; this is
# the second net for "cron never ran / VM was down / script was removed".
#
# Runs on the prod server from the NORMAL user's crontab, a few hours after the
# backup (backup is 21:00 UTC):  0 1 * * * check_backup_fresh.sh, installed in
# the stack folder beside backup_db.sh. Install steps:
# deploy/docs/db_backup_restore.md ("Setup").
#
# Alerts when backups/LAST_SUCCESS is missing or older than MAX_AGE_HOURS
# (default 26). Env overrides: BACKUP_DIR (default backups/ beside this script),
# ALERT_TO (else ops.env, then .env), SENDMAIL (else /usr/sbin/sendmail, else
# send_alert_mail.sh), MAX_AGE_HOURS.
# Exit 0 fresh | 1 stale or missing (alert sent) .
# =============================================================================
set -u

DIR="$(cd "$(dirname "$0")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$DIR/backups}"
# env_value FILE KEY: the last KEY= line, without CR or surrounding quotes.
# The file is read, never sourced.
env_value() {
    sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n 1 | tr -d '\r' \
        | sed -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}
# Recipient: environment, ops.env, OPERATOR_ALERT_EMAIL in .env, support@.
ALERT_TO="${ALERT_TO:-$(env_value "$DIR/ops.env" ALERT_TO)}"
ALERT_TO="${ALERT_TO:-$(env_value "$DIR/.env" OPERATOR_ALERT_EMAIL)}"
ALERT_TO="${ALERT_TO:-support@amphive.app}"
if [ -z "${SENDMAIL:-}" ]; then
    SENDMAIL=/usr/sbin/sendmail
    [ -x "$SENDMAIL" ] || SENDMAIL="$DIR/send_alert_mail.sh"
fi
MAX_AGE_HOURS="${MAX_AGE_HOURS:-26}"
MARKER="$BACKUP_DIR/LAST_SUCCESS"

if [ ! -e "$MARKER" ]; then
    WHY="$MARKER is missing (no backup has ever succeeded here, or it was deleted)"
elif [ -n "$(find "$MARKER" -mmin +$((MAX_AGE_HOURS * 60)) 2>/dev/null)" ]; then
    WHY="$MARKER is older than ${MAX_AGE_HOURS}h (last good backup: $(cat "$MARKER" 2>/dev/null || echo unknown))"
else
    exit 0
fi

{
    echo "To: $ALERT_TO"
    echo "Subject: [AmpHive] BACKUP MISSING or STALE (> ${MAX_AGE_HOURS}h)"
    echo
    echo "check_backup_fresh.sh on $(hostname): $WHY"
    echo
    echo "Check: crontab -l; tail -n 30 $DIR/backup.log; ls -l $BACKUP_DIR"
    echo "Runbook: deploy/docs/db_backup_restore.md"
} | "$SENDMAIL" -t >/dev/null || {
    echo "check_backup_fresh.sh: sendmail failed; $WHY" >&2
    logger -t amphive-backup -p user.err "alert mail not sent: $WHY" 2>/dev/null || true
}
exit 1
