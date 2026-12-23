#!/usr/bin/env bash
# =============================================================================
# AmpHive alert mailer: stands in for sendmail on a server that has no mail
# transport. Reads a message with To: and Subject: lines on stdin and sends it
# with curl through the SMTP_* settings in the .env beside this script
# (STARTTLS, as the backend does). -t is accepted and ignored.
#
#   printf 'To: you@example.com\nSubject: test\n\nhello\n' | ./send_alert_mail.sh
#
# Only the SMTP_* keys and OPERATOR_ALERT_EMAIL (used when the message has no
# To:) are read from .env. The password reaches curl on stdin, never as an
# argument, so ps cannot show it.
#
# Exit 0 sent | 1 not sent (reason on stderr).
# =============================================================================
set -u

DIR="$(cd "$(dirname "$0")" && pwd)"

die() { echo "send_alert_mail.sh: $1" >&2; exit 1; }

# env_value KEY: the last KEY= line of .env, without CR or surrounding quotes.
env_value() {
    sed -n "s/^$1=//p" "$DIR/.env" 2>/dev/null | tail -n 1 | tr -d '\r' \
        | sed -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}
# address "Name <a@b>" -> a@b
address() { sed -e 's/.*<\(.*\)>.*/\1/' -e 's/[[:space:]]//g'; }
# quoted VALUE: escaped for a double-quoted value in a curl config file.
quoted() { local v=${1//\\/\\\\}; printf '%s' "${v//\"/\\\"}"; }

HOST=$(env_value SMTP_HOST)
PORT=$(env_value SMTP_PORT)
PORT=${PORT:-587}
LOGIN=$(env_value SMTP_USER)
PASSWORD=$(env_value SMTP_PASSWORD)
FROM=$(env_value SMTP_FROM)
FROM=${FROM:-$LOGIN}
[ -n "$HOST" ] || die "SMTP_HOST is not set in $DIR/.env"
[ -n "$FROM" ] || die "neither SMTP_FROM nor SMTP_USER is set in $DIR/.env"

INPUT=$(tr -d '\r')
TO=$(printf '%s\n' "$INPUT" | sed -n -e '/^$/q' -e 's/^To:[[:space:]]*//p')
ADD_TO=""
if [ -z "$TO" ]; then
    TO=$(env_value OPERATOR_ALERT_EMAIL)
    ADD_TO=$TO
fi
RCPT=()
while IFS= read -r a; do
    [ -z "$a" ] || RCPT+=(--mail-rcpt "$a")
done <<EOT
$(printf '%s\n' "$TO" | tr ',' '\n' | address)
EOT
[ "${#RCPT[@]}" -gt 0 ] || die "no recipient: no To: line and no OPERATOR_ALERT_EMAIL"

MESSAGE=$(mktemp) || die "mktemp failed"
trap 'rm -f "$MESSAGE"' EXIT
{
    printf 'From: %s\n' "$FROM"
    printf 'Date: %s\n' "$(LC_ALL=C date -R)"
    printf 'MIME-Version: 1.0\nContent-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: 8bit\n'
    [ -z "$ADD_TO" ] || printf 'To: %s\n' "$ADD_TO"
    printf '%s\n' "$INPUT"
} > "$MESSAGE"

{
    [ -z "$LOGIN" ] || printf 'user = "%s:%s"\n' "$(quoted "$LOGIN")" "$(quoted "$PASSWORD")"
} | curl -sS -K - --url "smtp://$HOST:$PORT" --ssl-reqd --crlf \
        --mail-from "$(printf '%s' "$FROM" | address)" "${RCPT[@]}" -T "$MESSAGE" \
        --connect-timeout 20 --max-time 60
rc=$?
[ "$rc" -eq 0 ] || die "curl could not send the mail (exit $rc)"
