#!/usr/bin/env bash
# Local test for backup_db.sh, check_backup_fresh.sh and send_alert_mail.sh (no
# server, no docker, no network):
#   bash deploy/scripts/test_backup_alerts.sh
# The scripts are copied into a temp "stack folder" and run from there. Stub
# sudo/docker/curl/sendmail drive them down their success and failure paths.
# Exits non-zero if any assertion fails.
# shellcheck disable=SC2016  # the quotes in the FAIL message are meant literally
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
export W
STUBS="$W/stubs"; mkdir -p "$STUBS"
BASE="$W/base"
MAIL="$W/mail.txt"
LINK="https://objectstorage.test/p/SECRET-LINK-TOKEN/n/ns/b/amphive-db-backups/o/"
PASSWORD='pa"ss\word x'

cat > "$STUBS/sendmail" <<'EOF2'
#!/usr/bin/env bash
cat >> "$W/mail.txt"
EOF2
cat > "$STUBS/sudo" <<'EOF2'
#!/usr/bin/env bash
[ "${1:-}" = chown ] && exit 0
exec "$@"
EOF2
# The in-container `sh -c` and `tar` run for real, against $W/photos.
cat > "$STUBS/docker" <<'EOF2'
#!/usr/bin/env bash
case "$1" in
  ps) case "$*" in
        *service=db*) [ -n "${STUB_NO_DB:-}" ] || echo amphive-relay-db-1 ;;
        *service=backend*) [ -n "${STUB_NO_BACKEND:-}" ] || echo amphive-relay-backend-1 ;;
      esac ;;
  exec) shift 2
        case "$1" in
          pg_dump) echo PGDMP-FAKE ;;
          sh) sh -c "${3//\/app\/data\/plug-photos/$W/photos}" ;;
          tar) tar -czf - -C "$W/photos" . ;;
        esac ;;
esac
EOF2
# Uploads and mail both go through curl; both get their secrets on stdin (-K -).
cat > "$STUBS/curl" <<'EOF2'
#!/usr/bin/env bash
config=$(cat)
printf '%s\n' "$*" >> "$W/curl.args"
printf '%s\n' "$config" >> "$W/curl.stdin"
case "$*" in
  *smtp://*)
    prev=""
    for a in "$@"; do [ "$prev" = -T ] && cp "$a" "$W/smtp.msg"; prev=$a; done
    [ -z "${STUB_SMTP_FAIL:-}" ] || exit 67 ;;
  *)
    n=$(cat "$W/upload.count" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "$W/upload.count"
    if [ -n "${STUB_UPLOAD_FAIL:-}" ] || [ "$n" -le "${STUB_UPLOAD_BLIPS:-0}" ]; then
        echo "curl: (22) error for $config" >&2; printf 403; exit 22
    fi
    printf 200 ;;
esac
EOF2
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUBS/logger"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUBS/sleep"
chmod +x "$STUBS"/*

fail=0
ok() { echo "PASS $1"; }
bad() { echo "FAIL $1"; fail=1; }
assert() { local name=$1; shift; if "$@"; then ok "$name"; else bad "$name"; fi; }
check() { # name, expect (mail|nomail), [grep pattern]
    local got=nomail; [ -s "$MAIL" ] && got=mail
    if [ "$got" = "$2" ] && { [ -z "${3:-}" ] || grep -q -- "$3" "$MAIL"; }; then
        ok "$1"
    else
        bad "$1 (expected $2${3:+ containing '$3'}, got $got)"; [ -s "$MAIL" ] && cat "$MAIL"
    fi
    rm -f "$MAIL"
}

new_base() { # a fresh stack folder with everything the server has
    rm -rf "$BASE" "$W/photos" "$W/mail.txt" "$W/smtp.msg" "$W/curl.args" "$W/curl.stdin" "$W/upload.count"
    mkdir -p "$BASE/config" "$BASE/fw-nginx"
    for s in backup_db.sh check_backup_fresh.sh send_alert_mail.sh; do
        tr -d '\r' < "$HERE/$s" > "$BASE/$s"; chmod +x "$BASE/$s"
    done
    touch "$BASE/Caddyfile" "$BASE/docker-compose.relay.yml" "$BASE/config/mosquitto.conf" "$BASE/fw-nginx/nginx.conf"
    # CRLF and quotes on purpose: .env may have both.
    printf '%s\r\n' 'SMTP_HOST=smtp.example.test' 'SMTP_PORT=587' 'SMTP_USER=alerts@example.test' \
        "SMTP_PASSWORD=$PASSWORD" 'SMTP_FROM="AmpHive <support@example.test>"' \
        'OPERATOR_ALERT_EMAIL=env-operator@example.test' 'JWT_SECRET_KEY=not-for-the-mailer' > "$BASE/.env"
    printf 'ALERT_TO=ops@example.test\r\nBACKUP_UPLOAD_URL=%s\r\n' "$LINK" > "$BASE/ops.env"
}
# run SCRIPT: from the stack folder, everything printed kept in $W/output.
run() {
    PATH="$STUBS:$PATH" SENDMAIL="${TEST_SENDMAIL-$STUBS/sendmail}" bash "$BASE/$1" >> "$W/output" 2>&1
    echo $?
}
uploads() { grep -c -- ' -T ' "$W/curl.args" 2>/dev/null || true; }
dumps() { find "$BASE/backups" -name 'amphive-*.dump' | wc -l | tr -d ' '; }
: > "$W/output"; : > "$W/all.args"
# Nothing that is logged, mailed, printed or visible in ps may hold the link.
# shellcheck disable=SC2329  # called through assert
no_link_leak() {
    cat "$W/curl.args" >> "$W/all.args" 2>/dev/null
    ! grep -q SECRET-LINK-TOKEN "$W/output" "$W/all.args" "$BASE/backup.log" "$MAIL" "$W/smtp.msg" 2>/dev/null
}

# --- backup_db.sh ------------------------------------------------------------
new_base; rc=$(run backup_db.sh)
assert "success exits 0 (no photo folder)" [ "$rc" = 0 ]
assert "dump and config uploaded" [ "$(uploads)" = 2 ]
assert "upload URL is <link>YYYY/MM/<file>" grep -Eq "^url = \"${LINK}$(date -u +%Y/%m)/amphive-[0-9-]+\.dump\"$" "$W/curl.stdin"
assert "LAST_SUCCESS written" [ -s "$BASE/backups/LAST_SUCCESS" ]
for f in .env ops.env Caddyfile docker-compose.relay.yml fw-nginx/nginx.conf config/mosquitto.conf; do
    assert "config archive holds $f" grep -qx "$f" <(tar -tzf "$BASE"/backups/config-*.tar.gz)
done
assert "link not leaked on success" no_link_leak
check "success sends no mail" nomail

new_base; mkdir "$W/photos"; rc=$(run backup_db.sh)
assert "empty photo folder: exit 0" [ "$rc" = 0 ]
assert "empty photo folder: no photo archive" [ "$(uploads)" = 2 ]

new_base; mkdir "$W/photos"; echo jpg > "$W/photos/p1.jpg"; rc=$(run backup_db.sh)
assert "photos present: exit 0" [ "$rc" = 0 ]
assert "photos present: three uploads" [ "$(uploads)" = 3 ]
assert "photo archive holds the photo" grep -q p1.jpg <(tar -tzf "$BASE"/backups/plug-photos-*.tar.gz)

new_base; export STUB_UPLOAD_BLIPS=1; rc=$(run backup_db.sh); unset STUB_UPLOAD_BLIPS
assert "one failed attempt is retried: exit 0" [ "$rc" = 0 ]
assert "one failed attempt is retried: three PUTs" [ "$(uploads)" = 3 ]
check "one blip sends no mail" nomail

new_base; export STUB_UPLOAD_FAIL=1; rc=$(run backup_db.sh); unset STUB_UPLOAD_FAIL
assert "upload failure exits 2" [ "$rc" = 2 ]
assert "three tries per file" [ "$(uploads)" = 6 ]
assert "upload failure keeps the dump" [ "$(dumps)" = 1 ]
assert "upload failure writes no marker" [ ! -e "$BASE/backups/LAST_SUCCESS" ]
assert "link not leaked on upload failure" no_link_leak
check "upload failure mails ops.env ALERT_TO, names the step" mail "To: ops@example.test"
new_base; export STUB_UPLOAD_FAIL=1; rc=$(run backup_db.sh); unset STUB_UPLOAD_FAIL
check "upload failure mail has the log tail" mail "upload failed for"

new_base; printf 'ALERT_TO=ops@example.test\n' > "$BASE/ops.env"; rc=$(run backup_db.sh)
assert "no upload link exits 2" [ "$rc" = 2 ]
assert "no upload link: nothing sent to curl" [ ! -e "$W/curl.args" ]
assert "no upload link keeps the dump" [ "$(dumps)" = 1 ]
check "no upload link mails" mail "BACKUP_UPLOAD_URL is not set"

new_base; export STUB_NO_DB=1; rc=$(run backup_db.sh); unset STUB_NO_DB
assert "no DB container exits 1" [ "$rc" = 1 ]
check "no DB container mails, names step 1" mail "step: 1 find DB"

new_base; export STUB_NO_BACKEND=1; rc=$(run backup_db.sh); unset STUB_NO_BACKEND
assert "no backend container exits 2" [ "$rc" = 2 ]
assert "no backend container: the dump still uploads" [ "$(uploads)" = 2 ]
check "no backend container mails" mail "photos NOT backed up"

new_base; rm -r "$BASE/fw-nginx"; rc=$(run backup_db.sh)
assert "missing config item exits 2" [ "$rc" = 2 ]
check "missing config item mails" mail "config archive is incomplete"

new_base; mkdir "$BASE/backups"
for i in 1 2 3 4 5 6 7 8 9; do touch -d "$i days ago" "$BASE/backups/amphive-2000010$i-000000.dump"; done
rc=$(run backup_db.sh)
assert "newest 7 dumps kept" [ "$(dumps)" = 7 ]
assert "the oldest dump went" [ ! -e "$BASE/backups/amphive-20000109-000000.dump" ]

# No photos left: an old photo archive goes by age, a recent one stays, and the
# age rule never touches database dumps.
new_base; mkdir "$W/photos" "$BASE/backups" 2>/dev/null
touch -d '40 days ago' "$BASE/backups/plug-photos-20000101-000000.tar.gz" "$BASE/backups/amphive-20000101-000000.dump"
touch -d '10 days ago' "$BASE/backups/plug-photos-20000131-000000.tar.gz"
rc=$(run backup_db.sh)
assert "old photo archive removed by age" [ ! -e "$BASE/backups/plug-photos-20000101-000000.tar.gz" ]
assert "recent photo archive kept" [ -e "$BASE/backups/plug-photos-20000131-000000.tar.gz" ]
assert "old dump is not removed by age" [ -e "$BASE/backups/amphive-20000101-000000.dump" ]

# Who gets the mail: environment, ops.env, .env, support@.
new_base; export STUB_NO_DB=1 ALERT_TO=shell@example.test; run backup_db.sh >/dev/null; unset ALERT_TO
check "ALERT_TO from the environment wins" mail "To: shell@example.test"
printf 'BACKUP_UPLOAD_URL=%s\n' "$LINK" > "$BASE/ops.env"; run backup_db.sh >/dev/null
check "else OPERATOR_ALERT_EMAIL from .env" mail "To: env-operator@example.test"
rm "$BASE/.env"; run backup_db.sh >/dev/null; unset STUB_NO_DB
check "else support@amphive.app" mail "To: support@amphive.app"

# --- send_alert_mail.sh, as the default mailer -------------------------------
if [ -x /usr/sbin/sendmail ]; then
    echo "SKIP default-mailer cases: this machine has /usr/sbin/sendmail"
else
    new_base; : > "$W/output"
    export STUB_UPLOAD_FAIL=1; TEST_SENDMAIL="" run backup_db.sh >/dev/null; unset STUB_UPLOAD_FAIL
    assert "without sendmail the alert goes through send_alert_mail.sh" [ -s "$W/smtp.msg" ]
    assert "mail: STARTTLS to SMTP_HOST:SMTP_PORT" grep -q -- "--url smtp://smtp.example.test:587 --ssl-reqd --crlf" "$W/curl.args"
    assert "mail: envelope from and to" grep -q -- "--mail-from support@example.test --mail-rcpt ops@example.test " "$W/curl.args"
    assert "mail: From header" grep -qx "From: AmpHive <support@example.test>" "$W/smtp.msg"
    assert "mail: To header" grep -qx "To: ops@example.test" "$W/smtp.msg"
    assert "mail: Subject header" grep -q "^Subject: \[AmpHive\] BACKUP FAILED (exit 2)" "$W/smtp.msg"
    assert "mail: headers end before the body" [ "$(sed -n '1,/^$/p' "$W/smtp.msg" | grep -c '^Subject:')" = 1 ]
    assert "mail: no CR (curl --crlf adds them)" [ "$(tr -cd '\r' < "$W/smtp.msg" | wc -c | tr -d ' ')" = 0 ]
    assert "mail: login on stdin, quotes and backslash escaped" grep -qxF 'user = "alerts@example.test:pa\"ss\\word x"' "$W/curl.stdin"
    # Both spellings: as typed, and as escaped for the curl config.
    secret=(-e 'ss\word' -e 'ss\\word')
    assert "password not on a command line" [ "$(grep -cF "${secret[@]}" "$W/curl.args")" = 0 ]
    assert "password never printed, logged or mailed" [ "$(cat "$W/output" "$BASE/backup.log" "$W/smtp.msg" | grep -cF "${secret[@]}")" = 0 ]
    assert "other .env keys are not read into the mail" [ "$(grep -c not-for-the-mailer "$W/smtp.msg" "$W/curl.stdin" "$W/curl.args" | grep -c ':0$')" = 3 ]
    assert "link not leaked through the mail" no_link_leak

    new_base; : > "$W/output"
    export STUB_UPLOAD_FAIL=1 STUB_SMTP_FAIL=1; rc=$(TEST_SENDMAIL="" run backup_db.sh); unset STUB_UPLOAD_FAIL STUB_SMTP_FAIL
    assert "a failed alert mail keeps the exit code" [ "$rc" = 2 ]
    assert "a failed alert mail is logged" grep -q "alert mail was not sent: send_alert_mail.sh: curl could not send" "$BASE/backup.log"
    assert "a failed alert mail prints no password" [ "$(cat "$W/output" "$BASE/backup.log" | grep -cF "${secret[@]}")" = 0 ]

    new_base; rm -f "$W/smtp.msg"
    printf 'Subject: no recipient line\n\nbody\n' | PATH="$STUBS:$PATH" bash "$BASE/send_alert_mail.sh" -t >> "$W/output" 2>&1
    assert "no To: line falls back to OPERATOR_ALERT_EMAIL" grep -qx "To: env-operator@example.test" "$W/smtp.msg"
    : > "$BASE/.env"
    printf 'To: a@example.test\n\nbody\n' | PATH="$STUBS:$PATH" bash "$BASE/send_alert_mail.sh" >> "$W/output" 2>&1
    assert "no SMTP_HOST exits 1" [ "$?" = 1 ]
fi

# --- check_backup_fresh.sh ---------------------------------------------------
new_base; mkdir "$BASE/backups"
run check_backup_fresh.sh >/dev/null; check "missing LAST_SUCCESS mails ops.env ALERT_TO" mail "To: ops@example.test"
run check_backup_fresh.sh >/dev/null; check "missing LAST_SUCCESS says so" mail "missing"
date -u +%FT%TZ > "$BASE/backups/LAST_SUCCESS"
run check_backup_fresh.sh >/dev/null; check "fresh LAST_SUCCESS (in backups/ beside the script) sends no mail" nomail
touch -d '30 hours ago' "$BASE/backups/LAST_SUCCESS"
run check_backup_fresh.sh >/dev/null; check "stale LAST_SUCCESS (30h) mails" mail "older than 26h"
touch -d '25 hours ago' "$BASE/backups/LAST_SUCCESS"
run check_backup_fresh.sh >/dev/null; check "25h-old LAST_SUCCESS sends no mail" nomail
if [ ! -x /usr/sbin/sendmail ]; then
    rm "$BASE/backups/LAST_SUCCESS"; TEST_SENDMAIL="" run check_backup_fresh.sh >/dev/null
    assert "freshness check uses send_alert_mail.sh without sendmail" grep -q "BACKUP MISSING" "$W/smtp.msg"
fi

[ "$fail" = 0 ] && echo "ALL PASS" || echo "FAILED"
exit "$fail"
