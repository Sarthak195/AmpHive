# Host health and uptime alerts

Two watchers: one on the server, one outside it.

## On the server

`check_host_health.sh` runs from the host cron every 5 minutes and mails when:

- available memory drops below `MIN_MEM_MB` (default 100),
- free space on `/` drops below `MIN_DISK_FREE_PCT` (default 10),
- `HEALTH_URL` (default `http://127.0.0.1:8000/api/status`) fails or is non-2xx.
  `/api/status` answers 503 when the database is down; `/api/health` stays 200.

It runs outside the app, so it still alerts when the backend container is dead or
evicted. Each check has its own stamp file in `~/.amphive-health`, so a standing
fault mails once per `COOLDOWN_MIN` (default 360), not every run.

Mail goes to `ALERT_TO`: the environment, else `ops.env`, else
`OPERATOR_ALERT_EMAIL` in `.env`, else `support@amphive.app`. The server has no
mail transport, so `send_alert_mail.sh` sends it with curl through the `SMTP_*`
settings in `.env`.

### Install

Copying the scripts, `ops.env`, the mail test and the crontab are in
[db_backup_restore.md](db_backup_restore.md) ("Setup", steps 2 to 6).

Verify the check itself, on the server:

```sh
cd ~/amphive-relay
MIN_MEM_MB=999999 STAMP_DIR=/tmp/hh-test ./check_host_health.sh    # mails you, exits 1
```

Local test (no server, no mail): `bash deploy/scripts/test_host_health_alerts.sh`.

### When a `HOST HEALTH ALERT` arrives

On the server, from `~/amphive-relay`. Never build images on the server.

| The mail says | Look at | Usual fix |
|---------------|---------|-----------|
| available memory | `free -m`, `sudo docker stats --no-stream` | restart the container that has grown: `sudo docker compose -f docker-compose.relay.yml restart backend` |
| free disk on / | `df -h /`, `sudo docker system df`, `du -sh backups` | remove what is large and not needed (old images, stray dumps) |
| did not return 2xx | `curl -i http://127.0.0.1:8000/api/status`, `sudo docker compose -f docker-compose.relay.yml ps`, `sudo docker logs --tail 100 amphive-relay-backend-1` | `sudo docker compose -f docker-compose.relay.yml up -d` |

The admin console page `/admin/health` (GET `/api/admin/health`, admin only)
shows the same numbers live plus cgroup memory, backend memory, database size and
connections, and the last run of the reaper and the telemetry flush.

## From outside

`.github/workflows/uptime.yml` runs every hour and on demand (Actions tab,
"Uptime", "Run workflow"). It tries each check three times, 30 s apart. GitHub
mails the owner when a run fails, and pauses the schedule after 60 days without
repository activity.

| Failed check | Usual cause |
|--------------|-------------|
| `/api/status` | the server or a container is down, or Cloudflare cannot reach it. Try `curl -i https://amphive.app/api/status` |
| firmware file on `fw.amphive.app:8443` | the `fw-nginx` container is stopped, or the file is gone from the `firmware_images` volume. Gateways cannot update until it is fixed |
| TLS handshake with `mqtt.amphive.app:8883` | the broker is down, or serves a certificate the project CA did not sign. Gateways cannot connect |
| certificate good for 14 more days | renewal has stopped. Check `sudo docker logs amphive-relay-caddy-1`; for port 8443 also `sudo docker exec fw-nginx nginx -s reload` |

The firmware file it asks for is named in the workflow (`FIRMWARE_URL`); change
it there if that release is ever removed.
