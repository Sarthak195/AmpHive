#!/usr/bin/env bash
# Local test for check_host_health.sh (no server, no real mail, no network):
#   bash deploy/scripts/test_host_health_alerts.sh
# The script is copied into a temp "stack folder" and run from there. Stub
# sendmail/curl/df on PATH; MEMINFO_FILE points at a fixture.
# shellcheck disable=SC2016  # the quotes in the FAIL message are meant literally
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
STUBS="$W/stubs"; mkdir -p "$STUBS"
MAIL="$W/mail.txt"
BASE="$W/base"; mkdir -p "$BASE"
export W
for f in check_host_health.sh send_alert_mail.sh; do
    tr -d '\r' < "$HERE/$f" > "$BASE/$f"; chmod +x "$BASE/$f"
done
cat > "$STUBS/sendmail" <<EOF2
#!/usr/bin/env bash
cat >> "$MAIL"
EOF2
cat > "$STUBS/curl" <<'EOF2'
#!/usr/bin/env bash
case "$*" in
  *smtp://*)
    cat > /dev/null
    prev=""
    for a in "$@"; do [ "$prev" = -T ] && cp "$a" "$W/smtp.msg"; prev=$a; done ;;
  *)
    printf '%s\n' "$*" > "$W/health.args"
    if [ -n "${STUB_CURL_FAIL_ONCE:-}" ] && [ ! -e "$W/blip" ]; then touch "$W/blip"; exit 22; fi
    [ -z "${STUB_CURL_FAIL:-}" ] ;;
esac
EOF2
cat > "$STUBS/df" <<'EOF2'
#!/usr/bin/env bash
echo "Filesystem 1024-blocks Used Available Capacity Mounted"
echo "/dev/root 10000000 5000000 5000000 ${STUB_DISK_USED:-50}% /"
EOF2
printf '#!/usr/bin/env bash\n' > "$STUBS/sleep"
chmod +x "$STUBS"/*

fail=0
check() { # name, expect (mail|nomail), [grep pattern]
    local got=nomail; [ -s "$MAIL" ] && got=mail
    if [ "$got" = "$2" ] && { [ -z "${3:-}" ] || grep -q -- "$3" "$MAIL"; }; then
        echo "PASS $1"
    else
        echo "FAIL $1 (expected $2${3:+ containing '$3'}, got $got)"; [ -s "$MAIL" ] && cat "$MAIL"; fail=1
    fi
    rm -f "$MAIL"
}
run() { # fresh STAMP_DIR unless KEEP_STAMPS=1
    [ -n "${KEEP_STAMPS:-}" ] || rm -rf "$W/stamps"
    PATH="$STUBS:$PATH" SENDMAIL="${TEST_SENDMAIL-$STUBS/sendmail}" STAMP_DIR="$W/stamps" MEMINFO_FILE="$W/meminfo" \
        bash "$BASE/check_host_health.sh" >/dev/null 2>&1
}
meminfo() { printf 'MemTotal: 1013000 kB\nMemAvailable: %s kB\n' "$1" > "$W/meminfo"; }

meminfo 400000
run;                                   check "healthy host sends no mail" nomail
meminfo 51200
run;                                   check "low memory (50 MB) mails" mail "available memory 50 MB"
meminfo 400000; STUB_DISK_USED=95 run; check "low disk (5% free) mails" mail "free disk"
STUB_CURL_FAIL=1 run;                  check "failed health curl mails" mail "did not return 2xx"
STUB_CURL_FAIL_ONCE=1 run;             check "one failed try sends no mail" nomail
if [ -e "$W/blip" ] && [ ! -e "$W/stamps/health" ]; then echo "PASS one failed try starts no cooldown"
else echo "FAIL one failed try started the cooldown"; fail=1; fi

meminfo 51200
run;                                   rm -f "$MAIL"
KEEP_STAMPS=1 run;                     check "second run inside cooldown sends no mail" nomail
touch -d '7 hours ago' "$W/stamps/memory"
KEEP_STAMPS=1 run;                     check "after cooldown expires mails again" mail "available memory"

meminfo 400000
run; rm -f "$MAIL"
if grep -q 'http://127.0.0.1:8000/api/status$' "$W/health.args"; then echo "PASS default HEALTH_URL is /api/status"
else echo "FAIL default HEALTH_URL: $(cat "$W/health.args")"; fail=1; fi

meminfo 51200
run;                                   check "no ops.env: support@amphive.app" mail "To: support@amphive.app"
printf 'OPERATOR_ALERT_EMAIL=env-operator@example.test\r\n' > "$BASE/.env"
run;                                   check ".env OPERATOR_ALERT_EMAIL next" mail "To: env-operator@example.test"
printf 'ALERT_TO=ops@example.test\r\n' > "$BASE/ops.env"
run;                                   check "ops.env ALERT_TO before .env" mail "To: ops@example.test"
ALERT_TO=shell@example.test run;       check "environment ALERT_TO first" mail "To: shell@example.test"

if [ -x /usr/sbin/sendmail ]; then
    echo "SKIP default-mailer case: this machine has /usr/sbin/sendmail"
else
    printf 'SMTP_HOST=smtp.example.test\nSMTP_USER=a@example.test\nSMTP_PASSWORD=x\n' > "$BASE/.env"
    TEST_SENDMAIL="" run
    if grep -q 'HOST HEALTH ALERT' "$W/smtp.msg" 2>/dev/null; then echo "PASS without sendmail the alert goes through send_alert_mail.sh"
    else echo "FAIL default mailer"; fail=1; fi
fi

[ "$fail" = 0 ] && echo "ALL PASS" || echo "FAILED"
exit "$fail"
