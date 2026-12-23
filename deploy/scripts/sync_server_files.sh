#!/usr/bin/env bash
# =============================================================================
# Compare the server's files with the repo, or copy the repo's versions over.
# Run from Git Bash on the owner's laptop:
#
#   bash deploy/scripts/sync_server_files.sh            # only show differences
#   bash deploy/scripts/sync_server_files.sh --apply    # keep a dated copy, write
#
# Covers the compose file, the Caddyfile, fw-nginx/nginx.conf, the four ops
# scripts and the crontab. It never reads or writes .env, ops.env or config/.
# It restarts nothing: it prints the commands to run next.
#
# Files are written with LF line endings. Config files are rewritten in place,
# not replaced, because a container that mounts a single file would go on seeing
# the old one. Scripts are replaced, so a run in progress is not disturbed.
#
# AMPHIVE_SSH_HOST (default mqtt.amphive.app) and AMPHIVE_SSH_KEY (default
# ~/.ssh/oci_amphive) override the target, e.g. for a rebuilt server.
#
# Exit codes: 0 no differences, or applied | 1 differences (without --apply)
# | 2 bad usage, a missing file, or the connection or the copy failed.
# =============================================================================
set -euo pipefail

die() { echo "sync_server_files.sh: $*" >&2; exit 2; }

case "$#:${1:-}" in
  0:) APPLY=0 ;;
  1:--apply) APPLY=1 ;;
  *) die "usage: sync_server_files.sh [--apply]" ;;
esac

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HOST=${AMPHIVE_SSH_HOST:-mqtt.amphive.app}
KEY=${AMPHIVE_SSH_KEY:-$HOME/.ssh/oci_amphive}
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes
  -o "UserKnownHostsFile=\"$ROOT/deploy/config/prod_known_hosts\""
  -o StrictHostKeyChecking=yes -o ConnectTimeout=15 "ubuntu@$HOST")

# <path in the repo>:<path in /home/ubuntu/amphive-relay>. The crontab is last,
# so that the scripts it runs are written before it is installed.
FILES=(
  deploy/relay/docker-compose.relay.yml:docker-compose.relay.yml
  deploy/relay/Caddyfile:Caddyfile
  deploy/relay/fw-nginx/nginx.conf:fw-nginx/nginx.conf
  deploy/scripts/backup_db.sh:backup_db.sh
  deploy/scripts/check_backup_fresh.sh:check_backup_fresh.sh
  deploy/scripts/check_host_health.sh:check_host_health.sh
  deploy/scripts/send_alert_mail.sh:send_alert_mail.sh
  deploy/relay/crontab:crontab
)

[ -f "$KEY" ] || die "SSH key not found: $KEY"
[ -f "$ROOT/deploy/config/prod_known_hosts" ] || die "missing deploy/config/prod_known_hosts"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/repo/fw-nginx" "$WORK/server"
NAMES=()
for pair in "${FILES[@]}"; do
  src=${pair%%:*} name=${pair#*:}
  [ -f "$ROOT/$src" ] || die "missing in the repo: $src"
  tr -d '\r' <"$ROOT/$src" >"$WORK/repo/$name"
  NAMES+=("$name")
done

# Runs on the server: one tar of the listed files that exist, and nothing else.
# shellcheck disable=SC2016  # expands on the server, not here
FETCH='set -euo pipefail
cd /home/ubuntu/amphive-relay
t=$(mktemp -d); trap "rm -rf \"$t\"" EXIT
mkdir -p "$t/stack/fw-nginx"
for f in "$@"; do
  if [ -d "$f" ]; then echo "$f is a folder on the server, expected a file. Remove it first." >&2; exit 1; fi
  if [ "$f" != crontab ] && [ -e "$f" ]; then cp "$f" "$t/stack/$f"; fi
done
if [ -f "$HOME/fw-nginx/nginx.conf" ]; then cp "$HOME/fw-nginx/nginx.conf" "$t/old-fw-nginx.conf"; fi
if ! crontab -l >"$t/stack/crontab" 2>"$t/err"; then
  grep -q "no crontab" "$t/err" || { cat "$t/err" >&2; exit 1; }
  rm "$t/stack/crontab"
fi
rm -f "$t/err"
tar -C "$t" -cf - .'

"${SSH[@]}" "bash -s -- ${NAMES[*]}" <<<"$FETCH" >"$WORK/server.tar" \
  || die "could not read the files on $HOST (see above). Nothing was changed."
tar -C "$WORK/server" -xf "$WORK/server.tar" || die "bad answer from $HOST. Nothing was changed."

CHANGED=()
for name in "${NAMES[@]}"; do
  there="$WORK/server/stack/$name" here="$WORK/repo/$name"
  if [ ! -e "$there" ]; then
    echo "== $name: not on the server"
  elif cmp -s "$there" "$here"; then
    echo "== $name: same"
    continue
  else
    echo "== $name: differs (- server, + repo)"
    if diff -q --strip-trailing-cr "$there" "$here" >/dev/null; then
      echo "only the line endings differ"
    else
      diff -u --strip-trailing-cr --label "server:$name" --label "repo:$name" "$there" "$here" || true
    fi
  fi
  CHANGED+=("$name")
done

# Where the hand-started fw-nginx keeps its config. Shown for comparison only.
old="$WORK/server/old-fw-nginx.conf"
if [ -f "$old" ]; then
  echo "== old place ~/fw-nginx/nginx.conf (compare only, never written)"
  if diff -u --strip-trailing-cr --label "server:~/fw-nginx/nginx.conf" \
    --label "repo:fw-nginx/nginx.conf" "$old" "$WORK/repo/fw-nginx/nginx.conf"; then
    echo "same as the repo"
  fi
fi

echo
if [ "${#CHANGED[@]}" -eq 0 ]; then
  echo "The server matches the repo."
  exit 0
fi
if [ "$APPLY" = 0 ]; then
  echo "Differ: ${CHANGED[*]}"
  echo "Nothing was changed. --apply writes the repo's versions to the server."
  exit 1
fi

# Runs on the server, with a tar of the changed files on stdin.
# shellcheck disable=SC2016  # expands on the server, not here
INSTALL='set -euo pipefail
cd /home/ubuntu/amphive-relay
t=$(mktemp -d); trap "rm -rf \"$t\"" EXIT
tar -C "$t" -xf -
for f in "$@"; do
  if [ -e "$f" ] && [ ! -w "$f" ]; then echo "$f is not writable. Nothing written." >&2; exit 1; fi
done
keep="server-files-backup/$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$keep/fw-nginx"
for f in "$@"; do
  if [ "$f" = crontab ]; then
    crontab -l >"$keep/crontab" 2>/dev/null || true
  elif [ -e "$f" ]; then
    cp -p "$f" "$keep/$f"
  fi
done
echo "dated copy of what was there: $PWD/$keep"
for f in "$@"; do
  case $f in
    crontab) crontab "$t/crontab" ;;
    *.sh) install -m 755 "$t/$f" "$f" ;;
    *) mkdir -p "$(dirname "$f")"; cat "$t/$f" >"$f" ;;
  esac
  echo "wrote $f"
done'

tar -C "$WORK/repo" -cf - "${CHANGED[@]}" \
  | "${SSH[@]}" "bash -c $(printf '%q' "$INSTALL") install ${CHANGED[*]}" \
  || die "applying failed (see above). Run without --apply to see where the server stands."

changed() { [[ " ${CHANGED[*]} " == *" $1 "* ]]; }
dc="sudo docker compose -f docker-compose.relay.yml"
echo
echo "Nothing was restarted."
if changed docker-compose.relay.yml || changed Caddyfile || changed fw-nginx/nginx.conf; then
  echo "Next, on the server, in /home/ubuntu/amphive-relay:"
  if changed docker-compose.relay.yml; then
    echo "  $dc config -q"
    echo "  $dc up -d"
    echo "  $dc exec frontend nginx -s reload    # it keeps the old address of a recreated backend"
    echo "First time only. Before 'up -d', if fw-nginx was started by hand:"
    echo "  sudo docker stop fw-nginx && sudo docker rename fw-nginx fw-nginx-manual"
    echo "After 'up -d', give the new photo volume to the backend's user:"
    echo "  sudo chown 10001:10001 \"\$(sudo docker volume inspect -f '{{.Mountpoint}}' amphive-relay_plug_photos)\""
  fi
  if changed Caddyfile; then
    echo "  $dc exec caddy caddy validate --config /etc/caddy/Caddyfile"
    echo "  $dc exec caddy caddy reload --config /etc/caddy/Caddyfile"
  fi
  if changed fw-nginx/nginx.conf; then
    echo "  sudo docker exec fw-nginx nginx -t"
    echo "  sudo docker exec fw-nginx nginx -s reload"
  fi
fi
