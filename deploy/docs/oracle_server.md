# The production server (Oracle Cloud)

One Always Free VM, `amphive-micro`: `ap-mumbai-1`, E2.1.Micro (2 threads, 1 GB RAM, 2 GB swap,
45 GB disk, x86_64), Ubuntu 24.04, address 130.210.102.12 (use the name `mqtt.amphive.app`).
Login `ubuntu` with `~/.ssh/oci_amphive`; `docker` needs `sudo`. **Never build images on it.**

## What runs where

Compose project `amphive-relay` in `/home/ubuntu/amphive-relay`
([compose file](../relay/docker-compose.relay.yml), [crontab](../relay/crontab)).

| Service | Does | Open port |
|---|---|---|
| `caddy` | HTTPS for `amphive.app`, `cpo.`, `saans.` and the sslip name; gets the certificates | 80, 443 |
| `fw-nginx` | gateway firmware, `https://fw.amphive.app:8443/<file>` (small TLS records) | 8443 |
| `mqtt` | broker for the gateways, TLS | 8883 |
| `backend`, `frontend`, `db` | API (`127.0.0.1:8000` on the server), web app, PostgreSQL | none |

SSH (22, key only) is open too. A port needs both the Oracle security list and the server's
iptables. App mail leaves through `smtp.gmail.com:587` (port 25 is blocked).

The compose file, Caddyfile, `fw-nginx/nginx.conf`, ops scripts and crontab come from this repo.
`bash deploy/scripts/sync_server_files.sh` shows how the server differs; `--apply` writes them.

## saans, the other app on this server

The owner's app https://saans.amphive.app moved here from its own VM on 2026-12-25. It is a separate
compose project in `/home/ubuntu/saans` (container `saans`, no open port). Caddy reaches it over the
network `saans`, which this stack's compose file creates and which `db` and `mqtt` are not on. It may
use 420 MB, and if memory runs out the kernel ends it before the database.

- Keep the `saans.amphive.app` block in the Caddyfile and the `saans` network in the compose file.
  A deploy without them takes saans offline.
- saans promises to keep no log of its private links, so the `log default` filter in the Caddyfile
  hides them when a request fails. Keep that too.
- `/etc/saans.env` holds its keys. Without them every link its users shared stops working. AmpHive's
  backups do not include the keys, `~/saans/docker-compose.yml` or the image; the owner's laptop does.
- Start or update it with `cd ~/saans && sudo docker compose up -d`. Check
  `https://saans.amphive.app/api/health`.

## Files that exist only on the server

The newest 7 backups are in `~/amphive-relay/backups/`, uploads in the bucket
`amphive-db-backups` (30 days), and `pull_backup.ps1` copies the newest set to the owner's
laptop. See [db_backup_restore.md](db_backup_restore.md).

| On the server | Copy |
|---|---|
| `.env`, `ops.env`, `config/` (broker passwords, ACL, broker key) | `config-<TS>.tar.gz` |
| database | `amphive-<TS>.dump` |
| charger photos | `plug-photos-<TS>.tar.gz` |
| firmware images | **not backed up**; releases up to 2.10.0 are also in the bucket `amphive-fw` |
| certificates, broker messages | none needed, both are recreated |

## Everyday commands

```bash
# laptop, Git Bash, repo root
SSHO=(-i ~/.ssh/oci_amphive -o IdentitiesOnly=yes -o UserKnownHostsFile=deploy/config/prod_known_hosts
      -o StrictHostKeyChecking=yes -o ConnectTimeout=15)
ssh "${SSHO[@]}" ubuntu@mqtt.amphive.app
# server
cd ~/amphive-relay
dc() { sudo docker compose -f docker-compose.relay.yml "$@"; }
dc ps; free -h; df -h /; curl -s http://127.0.0.1:8000/api/status
dc logs --tail 100 -f backend
dc restart backend      # same container, same settings
dc up -d backend        # after a change to .env or the compose file, then:
dc exec frontend nginx -s reload    # or the site may answer 502 (it keeps the old backend address)
```

## Restart the server

Check that nobody is charging, then run `sudo reboot` on the server. Do not stop and start it in the
Oracle console: on 2026-12-25 Oracle had no free capacity for this shape in Mumbai, so a stopped VM
might not start again.

All containers come back by themselves: on 2026-12-25 both sites answered again within 90 seconds. If
`https://amphive.app/api/status` does not answer 200 by then, run `dc exec frontend nginx -s reload`,
because the frontend can keep an old backend address.

## Rebuild from nothing

Have ready: the newest dump, config and photo tarballs, and the firmware `.bin` files.

**1. New VM** (laptop with the Oracle CLI; IDs are in `status/oci-ids.env` of the move record).
Only two free E2.1.Micro VMs are allowed, and the other one is the owner's for other work. Terminate
only the lost one first, and keep its boot volume if the disk may still be readable.

```bash
AD=$(oci iam availability-domain list --query 'data[0].name' --raw-output)
IMAGE=$(oci compute image list -c "$COMPARTMENT" --operating-system "Canonical Ubuntu" \
  --operating-system-version 24.04 --shape VM.Standard.E2.1.Micro \
  --sort-by TIMECREATED --sort-order DESC --query 'data[0].id' --raw-output)
oci compute instance launch --availability-domain "$AD" -c "$COMPARTMENT" \
  --shape VM.Standard.E2.1.Micro --image-id "$IMAGE" --subnet-id "$SUBNET" \
  --assign-public-ip true --ssh-authorized-keys-file ~/.ssh/oci_amphive.pub \
  --display-name amphive-micro --wait-for-state RUNNING
```

In the console, give it a reserved public IP, so the address survives the VM.

**2. Oracle firewall.** In the console, check that `apps-seclist` lets `0.0.0.0/0` reach TCP
`22,80,443,8443,8883`. If the network `apps-vcn` is gone too, first create one with the VCN
wizard ("with Internet Connectivity").

**3. Host keys.** `ssh-keyscan NEW_IP > keys; ssh-keygen -lf keys`, compare with the fingerprints
in the instance's console history, then replace the three lines in
`deploy/config/prod_known_hosts` (each starts `mqtt.amphive.app,NEW_IP`) and commit.

**4. Server firewall, swap, Docker**, in this order, so that no Docker rules get saved:

```bash
ssh "${SSHO[@]}" ubuntu@NEW_IP
for p in 80 443 8443 8883; do sudo iptables -I INPUT -p tcp --dport $p -j ACCEPT; done
sudo netfilter-persistent save
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf && sudo sysctl --system
exit
tr -d '\r' < deploy/scripts/startup.sh | ssh "${SSHO[@]}" ubuntu@NEW_IP 'bash -s'
```

**5. Config.** `scp "${SSHO[@]}"` the dump, both tarballs and the `.bin` files (into `fw/`) to
the server's home folder, then on the server:

```bash
mkdir -p ~/amphive-relay/backups && cd ~/amphive-relay
sudo tar -xzpf ~/config-TS.tar.gz --numeric-owner -C ~/amphive-relay
sudo chown ubuntu:ubuntu .env ops.env Caddyfile docker-compose.relay.yml
sudo ls -ln config      # mosquitto_passwd and mosquitto_acl: owner 1883, mode 600
```

On the laptop, put the new address into the sslip name in `deploy/relay/Caddyfile`, then run
`AMPHIVE_SSH_HOST=NEW_IP bash deploy/scripts/sync_server_files.sh --apply`. It installs the
crontab too, so health alerts may arrive until the stack is up.

**6. Images**, on the laptop with Docker, from a fresh clone at the production commit (a used
checkout would copy `node_modules` and local files into the images):

```bash
docker build --platform linux/amd64 -t amphive_backend:latest backend
docker build --platform linux/amd64 -t amphive_frontend:latest frontend
docker save amphive_backend:latest amphive_frontend:latest | gzip \
  | ssh "${SSHO[@]}" ubuntu@NEW_IP 'gunzip | sudo docker load'
```

**7. Volumes and owners** (server, with `dc` from above; the backend is uid 10001):

```bash
dc up --no-start
vol() { sudo docker volume inspect -f '{{.Mountpoint}}' "amphive-relay_$1"; }
sudo cp ~/fw/*.bin "$(vol firmware_images)/"
sudo tar -tzf ~/plug-photos-TS.tar.gz | head    # the plug-<id> folders must land at the top
sudo tar -xzf ~/plug-photos-TS.tar.gz -C "$(vol plug_photos)"
sudo chown -R 10001:10001 "$(vol firmware_images)" "$(vol plug_photos)"
```

**8. Database**, restored before the backend ever starts (it recreates its own database role):

```bash
dc up -d db
until dc exec -T db pg_isready -h 127.0.0.1 -U postgres; do sleep 3; done
dc exec -T db pg_restore -U postgres -d amphive -1 --no-acl --no-owner < ~/amphive-TS.dump
dc up -d
```

**9. saans**, if it should come back too: load its image, put `/etc/saans.env` (root, mode 600) and
`~/saans/docker-compose.yml` back, then `cd ~/saans && sudo docker compose up -d`.

**10. DNS** (Cloudflare): point the A records `amphive.app`, `cpo`, `mqtt`, `fw` and `saans` at the new
address; `mqtt`, `fw` and `saans` stay DNS-only. Caddy then gets the certificates, and `fw-nginx` restarts
until the one for `fw` exists. See [cloudflare_and_mail.md](cloudflare_and_mail.md).

## Check afterwards

- `dc ps`: six services up, none restarting. `free -h`: memory to spare.
- `https://amphive.app/api/status` answers 200, `https://cpo.amphive.app` loads, sign-in works.
- `curl -sI https://fw.amphive.app:8443/amphive-gateway-2.10.0-direct.bin` answers 200.
- `openssl s_client -connect mqtt.amphive.app:8883 -CAfile deploy/config/mqtt-certs/ca.crt </dev/null`
  ends with `Verify return code: 0 (ok)`, and the gateway shows online.
- `~/amphive-relay/backup_db.sh` (no sudo) exits 0; `crontab -l` matches the repo.
- One real firmware update works.

## Idle servers can be taken back

Oracle may reclaim an Always Free VM that is idle: over 7 days, 95th percentile CPU use and
network use both below 20 percent
([Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)).
This quiet site can qualify, so keep the off-server backups current.
