# OTA image publishing: signed firmware from the server, port 8443

*Runbook for shipping gateway firmware over the direct-MQTT path. Canonical
background: [docs/FIRMWARE.md](../../docs/FIRMWARE.md) §6 to §8,
[docs/SECURITY.md](../../docs/SECURITY.md) §3.*

## Where images live

- **Folder:** the `firmware_images` volume on the server, mounted in the backend
  at `/app/data/firmware-images` (`FIRMWARE_IMAGE_DIR`).
- **Download address:** `https://fw.amphive.app:8443/<file>`
  (`FIRMWARE_PUBLIC_BASE_URL`), served read-only by the `fw-nginx` container.
  `fw.amphive.app` is a DNS-only record, so Cloudflare is not in the path.
- **Port 8443 is required.** The gateway's TLS code fails on large TLS records.
  `fw-nginx` sends small ones (`ssl_buffer_size 2k`). Caddy on port 443,
  Cloudflare and Oracle Object Storage all fail on the device, although a browser
  downloads the same file fine. A browser test therefore proves nothing about an
  address on another port.

The images are public on purpose: they contain no secrets (credentials live in
NVS, the broker CA cert is public) and the device checks each image's signature.

An OTA image must be:

1. **Signed:** the build appends an ECDSA (scheme v1) signature made with
   `firmware/secure_boot_signing_key.pem`. Firmware >= 1.4.0 verifies it in
   `esp_https_ota_finish` and refuses unsigned or forged images.
2. **Served over HTTPS from a public-CA host:** firmware >= 1.4.0 refuses
   `http://` URLs (and the backend rejects them in `CpoGatewayOtaRequest`), and
   validates the host cert against the built-in Mozilla bundle.

## The signing key

- Lives at `firmware/secure_boot_signing_key.pem` — **gitignored, never
  commit**. Generated 2026-07-10 on the dev box with
  `python -m espsecure generate_signing_key --version 1 secure_boot_signing_key.pem`
  (espsecure from the IDF v5.3.3 python env).
- **Back it up somewhere safe.** Every fielded device with fw ≥ 1.4.0 only
  accepts images signed with this exact key; if it is lost, the only recovery
  path is a physical USB reflash of every gateway.
- The build fails if the key file is missing; the public half is extracted at
  build time and embedded in the app (`signature_verification_key.bin`).

## Publish a release

1. Bump `PROJECT_VER` in `firmware/CMakeLists.txt` (reported in the MQTT
   `online` status, which is how you confirm the OTA took). Never reuse a
   version number for different bytes.
2. `idf.py build` (IDF v5.3.3). Ship `build/amphive-gateway.bin`, which is
   already signed. **Never ship `amphive-gateway-unsigned.bin`.**
3. Upload it: admin portal, **Firmware Releases**, **Upload image**. The backend
   checks the ESP image header, reads the version out of the binary, writes
   `amphive-gateway-<version>.bin` into the folder and registers its port 8443
   URL. The same from a shell:

   ```bash
   curl -X POST "https://amphive.app/api/admin/firmware-releases/upload" \
       -H "Authorization: Bearer <admin JWT>" \
       -H "Content-Type: application/octet-stream" \
       --data-binary @firmware/build/amphive-gateway.bin
   ```

4. Check the file: the status is 200 and the length matches your build.

   ```bash
   curl -sI "https://fw.amphive.app:8443/amphive-gateway-<version>.bin"
   ```

### If the upload answers 500

The image could not be written. The admin sees the reason and the backend log
has it too. A "Permission denied" means the volume is not owned by the backend's
user (uid 10001). On the server:

```bash
sudo chown 10001:10001 "$(sudo docker volume inspect -f '{{.Mountpoint}}' amphive-relay_firmware_images)"
```

### By hand, when the upload cannot be used

From the repo root:

```bash
SSH_OPTS="-i $HOME/.ssh/oci_amphive -o IdentitiesOnly=yes -o UserKnownHostsFile=deploy/config/prod_known_hosts -o StrictHostKeyChecking=yes -o ConnectTimeout=15"
scp $SSH_OPTS firmware/build/amphive-gateway.bin ubuntu@mqtt.amphive.app:/tmp/amphive-gateway-<version>.bin
ssh $SSH_OPTS ubuntu@mqtt.amphive.app
```

Then on the server (the file must be readable by `fw-nginx`, hence mode 644):

```bash
DIR="$(sudo docker volume inspect -f '{{.Mountpoint}}' amphive-relay_firmware_images)"
sudo install -m 644 /tmp/amphive-gateway-<version>.bin "$DIR/"
rm /tmp/amphive-gateway-<version>.bin
```

Then register the URL, so it shows in the OTA dropdown (this stores a pointer,
not the binary):

```bash
curl -X POST "https://amphive.app/api/admin/firmware-releases" \
    -H "Authorization: Bearer <admin JWT>" -H "Content-Type: application/json" \
    -d '{"version":"<version>","url":"https://fw.amphive.app:8443/amphive-gateway-<version>.bin"}'
```

See `GET`/`POST /api/admin/firmware-releases` in
[docs/API_REFERENCE.md](../../docs/API_REFERENCE.md).

## Update a gateway

From the CPO portal (Gateways, **Update firmware**, pick the version), or by
hand. The raw `firmware_url` field is admin-only (a `cpo`-role caller gets 403
and must use `release_id`):

```bash
curl -X POST "https://amphive.app/api/cpo/gateways/<gateway_id>/ota" \
    -H "Authorization: Bearer <admin JWT>" -H "Content-Type: application/json" \
    -d '{"firmware_url":"https://fw.amphive.app:8443/amphive-gateway-<version>.bin"}'
```

Watch the gateway's status topic or the CPO dashboard: it goes offline, reboots,
and reports the new `fw` version in its `online` status. The image commits
(`marking image valid`) only once it reaches the broker again, else the
bootloader rolls back to the previous slot.

## Migration state — ROLLED OUT (2026-07-10, updated 2026-07-11)

The log below keeps the addresses used at the time. Since the move to Oracle
Cloud, releases 1 to 7 are registered with `https://fw.amphive.app:8443/`
addresses.

**Current fleet firmware: signed `2.10.0-direct`** (live Wi-Fi signal on
telemetry; release 7, OTA'd 2026-11-20). Rollout log, newest first (NOTE: the
interim rollouts between `2.0.0` and `2.10.0` (2.1.0 to 2.9.0) are not
individually re-logged here; see git history / `docs/IMPLEMENTATION_STATUS.md`
and `docs/FIRMWARE.md`):

- **2026-11-20: `2.9.0-direct` to signed `2.10.0-direct`** on the real gateway
  `1cc3abb4fb54` (live Wi-Fi signal: `wifi_rssi` on at most one telemetry frame
  every 5 min, PR #157). Built from `d921ccd` with ESP-IDF v5.3.3 (same signing
  key, `sdkconfig` identical to 2.9.0); bin sha256
  `2f542a2c004e000fcfa682e023fdd730ac03a2db15e3a4186e64bf3fdb011b4c`, 1,048,564
  bytes. Published through the admin upload endpoint as release id 7
  (`https://storage.googleapis.com/amphive-fw-2/amphive-gateway-2.10.0-direct.bin`,
  public bytes verified), backend `d921ccd` deployed first. Events: `OTA_STARTED`
  17:15:10Z, `OTA_OK_REBOOTING` 17:15:34Z, `GATEWAY_BOOT` 17:15:45Z on
  `2.10.0-direct` (RSSI -4 dBm). The commissioning checklist passes 6 of 6 and
  shows the Wi-Fi signal as live. **Fallback: release 6 (`2.9.0-direct`).**

- **2026-07-15 — `1.9.0-direct` → signed `2.0.0-direct`** on the real gateway
  `1cc3abb4fb54` (multi-plug roster provisioning, PR #52). **Backend deployed
  first** (publishes the retained roster on `amphive/gateways/{gw}/config`),
  then the image was published via `deploy/scripts/publish_firmware.ps1`
  (`gs://amphive-fw/amphive-gateway-2.0.0-direct.bin`, anonymous-HTTPS-fetch
  verified) and triggered through `POST /api/cpo/gateways/1cc3abb4fb54/ota`.
  Gateway rebooted `1.9.0`→`2.0.0` in ~30s (rollback cancelled); **`last_seen`
  then advanced on 2.0.0**, confirming idle telemetry flows from the retained
  roster (the device learned plug 1 @192.168.1.6 from `.../config`, not the
  removed provisional slot). Built with **ESP-IDF v5.3.3** — the field-consistent
  toolchain. Published image: `amphive-gateway-2.0.0-direct.bin`.

- **2026-07-12 — `1.7.0-direct` → `1.7.1-direct`** on the real gateway
  `1cc3abb4fb54` (multi-plug regression fix + on-device verification).
  **1.7.0 shipped a regression** and was **pulled**: the multi-plug refactor
  dropped the pre-multi-plug "poll the provisioned plug from boot" behaviour, so
  a session-less gateway published no idle telemetry, its `last_seen` froze, and
  session starts 409'd "gateway offline" (confirmed live: last_seen frozen ~17
  min on 1.7.0). **1.7.1** pre-registers the provisioned plug at boot (idle
  telemetry flows immediately; real `plug_id` adopted by IP on first command).
  After OTA to 1.7.1 telemetry resumed (last_seen advancing) and a **billed
  single-plug session ran end-to-end** (session 28: 0.014 kWh, peak 681 W → 0.07
  coins, balance 497.79 → 497.72, ledger reconciled). Events: 1.7.0
  `OTA_OK_REBOOTING` 04:37:21 → (regression) → 1.7.1 back online 04:54:38 →
  telemetry confirmed 04:55:40. **Do not push `amphive-gateway-1.7.0-direct.bin`
  — it has the liveness regression.**
- **2026-07-11 ~21:56 IST — `1.5.0-direct` → signed `1.6.0-direct`** on the
  real gateway `1cc3abb4fb54`. Image published via
  `deploy/scripts/publish_firmware.ps1`
  (`gs://amphive-fw/amphive-gateway-1.6.0-direct.bin`, anonymous-HTTPS-fetch
  verified), triggered through `POST /api/cpo/gateways/1cc3abb4fb54/ota`.
  Events feed: `OTA_STARTED` 21:55:39 → `OTA_OK_REBOOTING` 21:56:03 → back
  online reporting `1.6.0-direct` by 21:56:08; stayed online on subsequent
  checks (rollback cancelled). **Operational note:** from 1.6.0 the
  provisioning portal is WPA2-locked by a per-device setup code printed
  only over serial at portal start — if this gateway ever re-enters the
  portal (Wi-Fi loss/reprovisioning), the code must be read via
  `idf.py monitor` (see docs/ESP32_CONNECTION.md §6).
- **2026-07-10 — `1.3.2-direct` → signed `1.5.0-direct`** end-to-end over
  direct-MQTT (skipping 1.4.0; `OTA_OK_REBOOTING` → offline → back online
  on 1.5.0, rollback cancelled). From 1.4.0 onward only signed images
  install. The backend https-only validation (`backend/schemas.py`) is
  **deployed**.

**Do not push the older `amphive-gateway-1.4.0.bin`/`-1.5.0.bin`/`-1.6.0-direct.bin`
(downgrade) or `-1.7.0-direct.bin` (liveness regression)**:
`2.10.0-direct` (release 7) is the current image and release 6 (`2.9.0-direct`)
is the OTA fallback (`1.7.1-direct` was the good one after the 1.7.0
regression). The admin firmware list has the registered releases. See
[docs/IMPLEMENTATION_STATUS.md](../../docs/IMPLEMENTATION_STATUS.md) for the
canonical status row.
