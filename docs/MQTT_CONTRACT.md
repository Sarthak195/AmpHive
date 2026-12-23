# AmpHive — MQTT Contract

*The exact topic/payload contract between the FastAPI backend
(`backend/services/mqtt_manager.py`) and the ESP32 gateway firmware
(`firmware/main/main.c`). Verified 2026-07-20 — firmware and backend agree.*

- **Broker:** Eclipse Mosquitto 2.0. Two listeners:
  - **`mqtts://mqtt.amphive.app:8883` — PUBLIC, the primary transport** (2026-07-10,
    "direct MQTT"; DNS-named since fw 2.3.0, 2026-07-20): devices/agents dial
    **outbound** TLS to this hostname, validating the broker cert (SANs carry
    the DNS name and the legacy VM IP) against the embedded AmpHive CA.
    Outbound-only traversal — works behind symmetric NAT/CGNAT with no
    overlay, STUN, or port-forwards. The address that fw < 2.3.0 hard-codes
    (`8.231.81.12`) belonged to Google Cloud and was released, so such a gateway
    cannot reach the broker any more and needs a USB flash. The broker cert
    still carries that IP SAN; it is unused.
  - **`mqtt://100.87.241.70:1883` — overlay-only, legacy/transition (historical)**:
    reachable only over the WireGuard overlay, which was retired by the
    2026-07-10 direct-MQTT pivot; the on-device overlay client (`microlink`)
    was removed 2026-08-02, so no fielded gateway can reach this listener
    anymore. Kept as the backend's path over the internal Docker network only.
- **Auth is enforced** on both listeners: `allow_anonymous false` + passwd file,
  plus **topic ACLs** (2026-07-10): every device has its **own** account
  (username == gateway_id, added via `deploy/scripts/add_gateway_user.ps1`),
  confined by `pattern readwrite amphive/gateways/%u/#` to its own subtree; the
  backend account has `amphive/#`. The shared `amphive-gateway` account and its
  broad grant were **retired 2026-07-10**. The firmware authenticates with NVS
  `mqtt_user`/`mqtt_pwd` — see [SECURITY.md §3](SECURITY.md).
- **Backend client id:** `amphive_backend_server` (paho-mqtt v2, `VERSION2`).
- **Gateway broker URL (firmware):** `AMPHIVE_DIRECT_MQTT=1` (the only build,
  fw ≥ 1.3.0) connects to the public broker, started right after Wi-Fi. As of
  fw 2.3.0 the default is the DNS name `mqtts://mqtt.amphive.app:8883`
  (un-pinned from the IP, with NVS self-migration for devices upgrading from
  the old hard-coded `mqtts://8.231.81.12:8883`); fw 1.3.0–2.2.x hard-code the
  IP form. A legacy overlay build (`AMPHIVE_DIRECT_MQTT=0`) once used
  `mqtt://100.87.241.70:1883`, started lazily once the overlay reached
  `CONNECTED`/`MONITORING` — that branch and the `microlink` component it
  depended on were **removed 2026-08-02**.
- **Namespace prefix:** `amphive/`.

---

## Topics

| Direction | Topic | QoS | Retained | Payload |
|-----------|-------|-----|----------|---------|
| backend → gateway | `amphive/gateways/{gateway_id}/plugs/{plug_id}/commands` | 1 | no | `{"action":"ON"\|"OFF","max_duration_seconds":<int>,"max_kwh":<float>,"max_current_a":<float>,"session_id":"<str>","local_ip":"<str>"}` OR `{"action":"SET_LIMITS","max_kwh":<float>,"max_duration_seconds":<int>,"max_current_a":<float>,"local_ip":"<str>"}` OR `{"action":"SET_INTERVAL","interval_ms":<int>}` OR `{"action":"OTA","url":"<http(s)>"}` |
| backend → gateway | `amphive/gateways/{gateway_id}/config` | 1 | yes | `{"v":1,"plugs":[{"plug_id":<int>,"local_ip":"<str>","max_current_a":<float\|null>}, ...]}` — the gateway's full plug roster (fw ≥ 2.0.0-direct) |
| gateway → backend | `amphive/gateways/{gateway_id}/telemetry` | 0 | no | `{"plug_id":<int>,"watts":<f>,"kwh":<f>,"voltage":<f>,"current":<f>,"relay":<bool>,"wifi_rssi":<int>,"status":"occupied"\|"available","session_id":"<str>","today_kwh":<f>,"month_kwh":<f>}` (`today_kwh`/`month_kwh` fw ≥ 2.4.0-direct; fw ≥ 2.8.0-direct omits `relay` from a session frame when the poll got no device-info reading, see the `relay` note below; `wifi_rssi` fw >= 2.10.0-direct, optional, see the `wifi_rssi` note below) |

> `voltage`/`current` are the plug's **measured** volts/amps (a Tapo P110 exposes
> both, ~2 dp). Because active power factor is < 1, `current` is **not**
> `watts/voltage` (apparent power != active power) — consumers must treat it as a
> real measurement, not derive it. A device that omits current falls back to a
> derived `watts/voltage` value (see the AmpHive Agent `PlugState.effective_current`).
> `max_current_a` (ON and SET_LIMITS) is the plug's effective current cap (amps)
> for on-device enforcement — its `plugs.max_current_a`, or the
> `DEFAULT_PLUG_CAP_A` default (see `services/caps.py`). The firmware trips
> `OVERCURRENT_CAP` at this per-plug threshold (debounced) and, as of fw ≥
> 2.2.0-direct, persists it in the session NVS blob so crash recovery re-arms
> the session's own cap rather than the gateway default. Older firmware ignores it.
| gateway → backend | `amphive/gateways/{gateway_id}/status` | 1 | yes | `{"status":"online","fw":"<ver>"}` (on connect) / `{"status":"offline"}` (LWT) |
| gateway → backend | `amphive/gateways/{gateway_id}/alarms` | 1 | no | `{"error":"THERMAL_CUTOFF"\|"OVERCURRENT_CUTOFF"\|"OVERCURRENT_CAP"\|"UNAUTHORIZED_ON"\|"UNMETERED_CONSUMPTION","plug_id":<int>}` (UNMETERED_CONSUMPTION additionally carries `"kwh":<f>,"today_kwh":<f>,"month_kwh":<f>`, fw ≥ 2.4.0-direct) or `{"event":"OTA_STARTED"\|"OTA_OK_REBOOTING"\|"OTA_FAILED"\|"OTA_REFUSED_SESSION_ACTIVE"\|...}` or (software agent) `{"event":"LOCAL_LIMIT_CUTOFF","reason":"ENERGY_LIMIT"\|"DURATION_LIMIT","plug_id":<int>}` or (fw ≥ 2.8.0-direct diagnostics, see the note below) `{"event":"GATEWAY_BOOT",...}` / `{"error":"PLUG_UNREACHABLE","plug_id":<int>,"failures":<int>}` / `{"event":"PLUG_RECOVERED","plug_id":<int>,"down_s":<int>}` |
| gateway → backend | `amphive/gateways/{gateway_id}/logs` | 0 | no | raw WARN/ERROR log line as plain text (fw ≥ 2.1.0-direct). fw ≥ 2.8.0 holds lines while MQTT is down and replays them on reconnect as `[offline] <line>`; the backend strips that marker before reading the level letter. Field diagnostics — persisted as `gateway_logs` rows (see `services/mqtt/logs.py`), no notify/socket fan-out. Covered by the `amphive/gateways/%u/#` ACL. |
| agent → backend | `amphive/gateways/{gateway_id}/discovery` | 1 | no | `{"unique_id":"<str>","provider":"<str>","model":"<str>","alias":"<str>","capabilities":["switch","power","energy"]}` |
| backend → agent | `amphive/gateways/{gateway_id}/assign` | 1 | yes | `{"<unique_id>":<plug_id:int>, ...}` (full map for the gateway) |
>
> `wifi_rssi` (fw >= 2.10.0-direct) is the gateway's current Wi-Fi signal to its AP in dBm (an int). It is gateway-wide, not per plug, and is present on at most one telemetry frame every 5 minutes (the first frame after boot, then every 300 s). The backend (`parse_wifi_rssi` in `services/mqtt/telemetry.py`) accepts only an integer in -127..0 and ignores a missing, null, bool, string, non-integral or out-of-range value. It reads the field before any per-plug validation and keeps the latest value plus its receive time in memory on the MQTT manager (`live_wifi_rssi`), with no DB write. A frame without the field keeps the previous value, and a backend restart forgets it until the next report. The C10 checklist uses it (see API_REFERENCE.md).

The backend subscribes with wildcards: `amphive/gateways/+/telemetry` (QoS 0),
`amphive/gateways/+/status` (QoS 1), `amphive/gateways/+/discovery` (QoS 1),
`amphive/gateways/+/alarms` (QoS 1), and `amphive/gateways/+/logs` (QoS 0).
Alarm/event messages are persisted as `gateway_events` rows (tenant resolved
from the gateway) and broadcast to clients via the `gateway_alarm` Socket.io
event; a CPO reads them through `GET /api/cpo/events` and clears them with
`POST /api/cpo/events/{id}/ack`. Log lines are persisted as `gateway_logs`
rows (plain-text payload, matched and dispatched *before* the JSON parse in
`services/mqtt/router.py` — see `services/mqtt/logs.py`) with **no**
notify/socket fan-out (a diagnostics feed, not an alert); a CPO reads them
through `GET /api/cpo/gateways/{gateway_id}/logs`, an admin cross-tenant
through `GET /api/admin/gateway-logs`, and they are pruned after
`GATEWAY_LOGS_RETENTION_DAYS` (default 14) by the session reaper's
`reap_gateway_logs_once()`.

The `relay` field (firmware ≥ 1.5.0) is the plug's **actual** reported relay
state (`device_on`), distinct from `status` (the gateway's own session state).
It lets the backend/UI show the physical relay and underpins the firmware's
`UNAUTHORIZED_ON` guard: a relay ON with no active session (physical button /
Tapo app / stale NVS resume) is forced OFF locally and alarmed.

`relay` is **not always present** as of fw ≥ 2.8.0-direct. A poll that got
the energy sample but no `get_device_info` reading has no relay state, and
the firmware no longer reports one it didn't read (before 2.8.0 a failed
`get_device_info` went out as relay OFF, forensics F4). A session frame from
such a poll still goes out, for billing and liveness, just **without**
`"relay"`. An idle poll without a relay reading sends **no frame at all**,
since an idle frame without `relay` would read as relay OFF. (A poll with no
energy sample sends nothing, idle or not.) When `relay` is missing the
backend falls back to the frame's status (`services/mqtt/telemetry.py`:
`payload.get("relay", status == "occupied")`), so a relay-less session frame
reads as relay ON. Offline-resync frames always carry `relay` (below).

> **`today_kwh`/`month_kwh` + `UNMETERED_CONSUMPTION` (offline-consumption
> detection, fw ≥ 2.4.0-direct).** A P110's `get_energy_usage` response also
> carries `today_energy`/`month_energy` — calendar counters maintained **on
> the plug itself**, independent of the ESP32 gateway, that keep advancing
> even while the gateway is fully unreachable. This closes a real gap: a plug
> manually toggled on/off (physical button, Tapo app) while its gateway was
> offline delivered energy the gateway's own session-relative `kwh`
> integrator never saw at all, so it went completely unbilled/unflagged.
> Two complementary mechanisms use these counters:
> 1. **Continuous telemetry fields** — every telemetry frame (idle or not)
>    now carries `today_kwh`/`month_kwh` (kWh, converted from the plug's raw
>    Wh integers) so the backend can cross-check them against billed sessions
>    on an ongoing basis (`services/mqtt/telemetry.py` `_persist_telemetry`):
>    a jump on either counter with **no ACTIVE session** covering the plug —
>    most notably the very first frame after a gateway reconnects from an
>    outage — raises the alarm below. `plugs.last_today_energy_kwh` /
>    `last_month_energy_kwh` persist the last-seen reading per plug so the
>    check survives a backend restart.
> 2. **The firmware's own one-shot report** — `firmware/main/tapo_protocol.c`
>    `tapo_plug_reconcile_idle_baseline()` runs the same day/month
>    cross-check on-device against an NVS-persisted idle baseline (namespace
>    `"energy"`, key `"bl_<plug_id>"`) and publishes
>    `{"error":"UNMETERED_CONSUMPTION","plug_id":<int>,"kwh":<estimate>,
>    "today_kwh":<f>,"month_kwh":<f>}` on `/alarms` once per detected episode.
>    Idempotent/lossless across an offline gap: the on-device baseline only
>    advances once the report is actually delivered (MQTT connected), so an
>    undelivered report keeps re-computing against the same pre-gap reference
>    on every poll instead of silently evaporating.
>
> **Reset vs. real consumption.** Either counter regressing (beyond a small
> rounding epsilon) is a calendar rollover — `today_energy` resets nightly on
> the plug's own clock, `month_energy` far less often — or a plug-side
> reset, **not** consumption, so it never alarms; `month_energy` is preferred
> as the more reliable signal across a multi-hour/day gateway outage (it
> resets far less often than `today_energy`), with a same-logic fallback to
> the other counter when just one of the two has rolled over. Both the
> firmware (`tapo_plug_reconcile_idle_baseline`) and the backend
> (`_persist_telemetry`) apply this exact rule independently. This is
> distinct from the existing `ENERGY_COUNTER_RESET_DROP_KWH` logic
> (`services/mqtt/telemetry.py`), which detects the **gateway's own**
> session-relative `kwh` counter resetting (an ESP32 reboot/NVS loss) — that
> mechanism can't see a plug-side-only event at all, which is exactly the gap
> this one closes. `GatewayEvent.event_type = "UNMETERED_CONSUMPTION"`
> (severity `warning`) additionally bell-notifies every CPO of the tenant
> (`services/mqtt/alarms.py` `_notify_cpos_unmetered_consumption`), on top of
> the usual passive `gateway_events`/`gateway_alarm` feed every alarm type
> gets.

> **fw ≥ 2.8.0-direct diagnostics on `/alarms` (backend side 2026-10-20).**
> Three informational reports for field forensics — the 2026-10-20 45-day log
> forensic found the gateway resetting about once per powered hour with the
> cause never recorded, and plug-side LAN outages failing silently. Exact
> payloads:
>
> ```json
> {"event":"GATEWAY_BOOT","fw":"2.8.0-direct","reset_reason":"brownout","reset_code":9,"boot_count":42,"wifi_rssi":-79,"last_wifi_reason":2,"wifi_attempts":3,"min_free_heap":123456,"uptime_s":12}
> {"error":"PLUG_UNREACHABLE","plug_id":1,"failures":3}
> {"event":"PLUG_RECOVERED","plug_id":1,"down_s":95}
> ```
>
> The backend (`services/mqtt/alarms.py` `_handle_gateway_alarm`) folds the
> values into the event's `detail`:
>
> - `GATEWAY_BOOT` — severity `info`, gateway-wide (no `plug_id`): "Gateway
>   booted (fw 2.8.0-direct): reset reason brownout [9], boot #42, Wi-Fi RSSI
>   -79 dBm after 3 attempts, last Wi-Fi failure reason 2, min free heap
>   123456 B."
> - `PLUG_UNREACHABLE` — severity `warning`: "Gateway couldn't get a complete
>   reading from the plug 3 times in a row - readings may pause until it
>   answers." The firmware raises it once after 3 polls in a row that didn't
>   come back complete: no answer at all, or a partial one (the energy sample
>   arrived but `get_device_info` failed, say). So it doesn't by itself mean
>   the plug is off the LAN.
> - `PLUG_RECOVERED` — severity `info`: "Plug reachable again after ~95 s."
>
> All values are **untrusted**. Each field is coerced on its own — `fw` and
> `reset_reason` are reduced to `[A-Za-z0-9._+-]` (32 chars max), numbers are
> rounded and range-checked — and a missing or malformed field just drops its
> clause (a bare `{"event":"GATEWAY_BOOT"}` reads "Gateway booted.";
> `PLUG_UNREACHABLE`/`PLUG_RECOVERED` without their number fall back to the
> sentence without it). `last_wifi_reason` `0` means "no Wi-Fi failure since
> boot" and is left out (ESP-IDF reason codes start at 1); `uptime_s` is
> accepted but not shown. Every alarm's `detail` is capped at 255 characters
> (the `gateway_events.detail` column). None of the three finalizes a
> session, enters maintenance, or rings a bell — they are persisted as
> `gateway_events` and broadcast as `gateway_alarm` like every alarm, and the
> plug-scoped two go through the same plug-ownership check. `GATEWAY_BOOT`
> and `PLUG_RECOVERED` are forensic records, not alerts, so the backend
> stores them **already acknowledged** (`_PRE_ACKED_EVENT_TYPES`). The CPO
> alert strip fetches the newest 50 *unacknowledged* events and drops info
> rows only in the browser, so a boot report per chip reset would otherwise
> crowd older criticals out of that window (and tick the Health badge each
> time). `PLUG_UNREACHABLE` (`warning`) stays unacknowledged and shows in
> the strip; the two info events are listed on the Health page with
> "Unacknowledged only" unticked. The driver's session monitor never renders
> an info-level event as an alarm banner — a newer `PLUG_RECOVERED` clears
> an earlier `PLUG_UNREACHABLE` banner for the same plug.

> **`/discovery` + `/assign` (software gateways only).** These two topics belong
> to the **AmpHive Agent** ([AMPHIVE_AGENT.md](AMPHIVE_AGENT.md)) — a software
> gateway that adopts non-AmpHive plugs (Kasa/Tapo, Shelly, …). The **ESP32
> firmware does not use them.** plug_id is **backend-authoritative**: the MQTT
> `plug_id` in every command/telemetry payload *is* the global DB `plugs.id`
> (`_persist_telemetry` looks up `Plug.id == plug_id`), so an agent must never
> invent local ids. Instead it announces each discovered device by a stable
> `unique_id` (brand-scoped, MAC-derived — stable across reboots/IP changes) on
> `/discovery`; the backend upserts a `Plug` keyed by `(gateway_id, unique_id)`,
> letting the DB assign `plugs.id`, then publishes the **retained** full
> `{unique_id: plug_id}` map on `/assign`. The agent adopts those ids and only
> then starts publishing telemetry under them. Retained so a restarted/late agent
> re-learns its ids immediately. Discovery for an **unclaimed** gateway (no
> `gateways` row) is dropped — claim the gateway first.

> **`kwh` is session-relative.** The telemetry `kwh` field is energy consumed
> **this session** (`meter − session_baseline` on the firmware), **not** the
> plug's lifetime meter. The backend bills it directly (`kwh × COINS_PER_KWH`),
> so the firmware subtracts the baseline captured at `ON`; publishing the raw
> lifetime integrator re-bills the plug's whole history every session (fixed
> 2026-07-06 in `firmware/main/main.c`, **verified on-device the same day** —
> consecutive sessions each started at `kwh: 0.0000` on the wire). Idle (no
> active session) reports `0`.

> **`session_id` round-trip.** On `ON` the backend includes the DB session id as
> a **string** (`send_plug_command(..., session_id=…)`); the firmware persists it
> for crash recovery and echoes it in every telemetry payload (empty string when
> idle). The backend attributes a reading to that exact session — guarded so it
> must still be `ACTIVE` and on the same plug — falling back to "the active
> session on this plug" when the id is empty/absent (e.g. pre-`session_id`
> firmware). The **offline-resync** path (`resync_offline_logs`) **also carries
> `session_id`** as of fw ≥ 2.1.0-direct (TD#24): the NVS ring entry stores a
> compact `uint32_t` session id (not the 32-char string) and the replayed payload
> echoes it plus `relay` and `offline:true`. The backend attributes each buffered
> reading to its exact session (dropping it if that session already finalized),
> and the `offline:true` flag stops a historical frame from driving live relay
> actuation (REC-02). Idle buffered frames omit `session_id` and set `relay:false`
> so the backend's idle guard drops them.

> **`SET_LIMITS` re-caps a running session without re-baselining.** To change a
> live session's watchdog thresholds (energy + duration caps) mid-charge, the
> backend sends `SET_LIMITS` — **not** a second `ON`. The firmware's `ON` handler
> re-reads the meter baseline on *every* `ON`, so re-sending `ON` mid-session
> would reset `start_energy_kwh` and re-bill from zero. `SET_LIMITS` updates
> **only** `max_kwh` and `max_duration_s` (then re-persists to NVS) and leaves
> `start_energy_kwh`, `start_time_s`, `session_active`, and `session_id`
> untouched, so accumulated billing is unaffected. When the payload carries
> `max_current_a` (> 0) the firmware also re-arms the session's OVERCURRENT_CAP
> watchdog at it and resets the debounce; omitted, the running cap is left
> intact. It is a **no-op when no
> session is active** on the addressed plug (logged and ignored). `local_ip`
> targets the physical plug on a multi-plug gateway (TD#20), exactly as ON/OFF.

> **Retained plug roster `/config` (fw ≥ 2.0.0-direct) — the primary plug source.**
> The backend publishes each gateway's full plug list — **retained**, QoS 1 — on
> `amphive/gateways/{gw}/config` as `{"v":1,"plugs":[{plug_id, local_ip,
> max_current_a}, …]}` (no plug `name`: the firmware slot has none, and dropping
> it keeps 4 plugs under the device's 512 B inbound buffer). The gateway
> subscribes on connect and (re)builds its per-plug slot table from it
> (`handle_plug_roster`): a new `plug_id` is tracked, a changed `local_ip` re-IPs
> the slot, and a plug **dropped** from the roster is flagged and freed by the
> telemetry task once idle (an **active** session is never reaped). An empty
> `plugs:[]` frees all non-active slots. Because it is retained, a rebooting
> gateway gets the current roster the instant it subscribes — which is what lets
> the firmware drop the old captive-portal plug IP and the boot-time provisional
> slot. The backend republishes it on gateway `online` (every reconnect —
> idempotent because retained), after a plug **create**/**update**
> (`routers/cpo.py _publish_gateway_roster`), and after an agent discovery upsert
> (`MQTTManager.publish_plug_roster` / `_publish_roster_for_gateway`). The topic
> is inside the existing `amphive/gateways/%u/#` ACL — no ACL change, no DB
> migration (SECURITY.md §8.5). `local_ip` is normally a bare IP (the firmware
> builds `http://<local_ip>/app/...` with a plain substitution, so a real
> P110 — always on port 80 — just works); as of the change adding
> `PLUG_IP_MAX_LEN` (`firmware/main/session_nvs.h`, built but not yet
> OTA'd/deployed) it MAY also carry a `":port"` suffix (e.g.
> `"192.168.1.50:9441"`), letting several simulated plugs share one LAN IP on
> a bench rig (`tools/p110_sim/`) without any backend change — `plugs.local_ip`
> was always an unvalidated `String(45)`. Bare-IP entries are unaffected.

> **`local_ip` targets the plug (multi-plug, TD#20).** One ESP32 gateway can
> drive several P110s, so ON/OFF carry the target plug's LAN IP (the backend
> stores it as `plugs.local_ip` and ships it on every ON/OFF —
> `send_plug_command(..., local_ip=…)`). The firmware keeps a **per-plug** slot
> (its own KLAP session + energy meter) keyed by the topic's `plug_id`, binding
> that slot's IP from the payload — so a command for plug B can no longer actuate
> plug A, and telemetry is published under each plug's own id. As of fw
> 2.0.0-direct the retained `/config` roster (above) is the **primary** source of
> a plug's IP; the ON/OFF `local_ip` is now a live refresh/fallback (and the way
> pre-2.0.0 firmware, which didn't subscribe to the roster, learned its plug).
> `local_ip` is **absent** on `SET_INTERVAL` (the poll cadence is gateway-wide)
> and `OTA` (gateway-scoped). Older single-plug firmware ignores the field and
> falls back to its one provisioned target plug, so adding it is backward-safe.
> On gateway reconnect the backend both republishes the retained roster and
> re-sends OFF (with `local_ip`) to every idle plug (the operator bell for that
> OFF is gated — see "Offline debounce + orphan bell gating" below).

> **Note on topic shape:** telemetry is published **per-gateway**
> (`.../{gateway_id}/telemetry`) with `plug_id` inside the JSON body — *not* the
> per-plug `.../plugs/{plug_id}/telemetry` shape some product docs describe.
> Firmware and backend both use the per-gateway form, so they are consistent;
> only `requirements.md` is out of date.

---

## Command publishing (backend)

> **Opt-in charging limits (2026-08-02).** `max_kwh`/`max_duration_seconds` are
> now opt-in at the API layer (`SessionStartRequest`/`QueueChargeRequest`
> default to `None` — "charge until stopped"), but the firmware's local relay
> watchdog has no wire representation for "no limit": an **omitted** field
> falls back to the firmware's OWN old hard default (14400 s / 30 kWh), and a
> **present-but-zero** value trips the watchdog on the very next poll
> (`elapsed_s >= 0` / `consumed_kwh >= 0` are always true — an instant
> cutoff). So every caller that publishes `ON`/`SET_LIMITS` resolves `None` to
> a large "practically unlimited" sentinel first
> (`services/mqtt_manager.py UNLIMITED_DURATION_SECONDS` / `UNLIMITED_MAX_KWH`,
> via `firmware_duration()`/`firmware_max_kwh()`) — the gateway always
> receives a concrete numeric watchdog pair, never `null`/omitted/`0`. The
> REAL stop conditions for an unlimited session are backend-side (balance
> exhaustion, gateway-offline reaping, overcurrent, plug caps); the sentinels
> only keep the on-device watchdog from tripping first.

- `MQTTManager.send_plug_command(gateway_id, plug_id, action, max_duration=14400, max_kwh=30.0, session_id=None, local_ip=None, max_current_a=None, wait=True)`
  publishes to the command topic at QoS 1 and `wait_for_publish(timeout=3.0)`,
  returning `is_published()`. `/api/sessions/start` passes `session_id=session.id`,
  `local_ip=plug.local_ip` and `max_current_a=effective_plug_cap(plug)` on `ON`
  and returns HTTP 500 if the publish fails; `max_duration`/`max_kwh` are
  always the resolved (never-`None`) values from `firmware_duration()`/
  `firmware_max_kwh()` above — the function's own `14400`/`30.0` keyword
  defaults are an inert fallback no real caller relies on.
  `/api/sessions/stop` (via `finalize_charging_session`) omits `session_id`,
  passes `local_ip=plug.local_ip`, and ignores the result (best-effort OFF).
  `wait=False` (event-loop callers, e.g. the reconnect OFF republish) skips the
  blocking broker-ack wait.
- `MQTTManager.send_plug_interval(gateway_id, plug_id, interval_ms)`
  publishes the `SET_INTERVAL` command at QoS 1 to configure the gateway's telemetry reporting interval.
- `MQTTManager.send_plug_limits(gateway_id, plug_id, max_kwh, max_duration_seconds, local_ip=None, max_current_a=None)`
  publishes the `SET_LIMITS` command at QoS 1 (blocking `wait_for_publish(timeout=3.0)`,
  returns `is_published()`) to re-cap a **running** session's energy/duration
  watchdog thresholds without re-baselining (see the `SET_LIMITS` note above).
  **Wired best-effort into `PATCH /api/sessions/{id}/limits` (2026-07-14):** after
  the limit change commits, the route pushes the session's current `max_kwh` +
  `max_duration_seconds` (both, always, resolved through `firmware_max_kwh()`/
  `firmware_duration()` so a still-unlimited side is sent as the sentinel, not
  omitted) plus `max_current_a=effective_plug_cap(plug)` (so an operator's
  mid-session cap change lands on-device too) so RAISING a limit above the
  value baked into the original `ON` takes effect on-device; a failed publish
  never fails the request (the telemetry-path backend mirror still enforces
  within ~1 s).
- `MQTTManager.send_gateway_ota(gateway_id, plug_id, firmware_url)`
  publishes an `OTA` command at QoS 1. Triggered by
  `POST /api/cpo/gateways/{id}/ota` (RBAC + tenant-scoped; requires the
  gateway `ONLINE` — the status flag, not telemetry freshness, so a gateway
  whose plug is unreachable can still be updated — and to have ≥1 plug, since
  the firmware only subscribes to the per-plug command topic, so the OTA
  command rides one of the gateway's plug topics and the firmware ignores the
  plug_id for OTA). The gateway
  downloads the image into its passive OTA slot and reboots
  (rollback-protected); it refuses the update while a session is active.
  The `url` must be reachable by the **gateway**: for direct-MQTT devices
  (fw ≥ 1.3.0) that means a **public** URL, and fw ≥ 1.3.1 validates
  `https://` hosts against the built-in Mozilla CA bundle — prefer HTTPS
  (plain HTTP is accepted but MITM-able on the public internet). Verified
  over the direct path 2026-07-10 (`1.3.0 → 1.3.1`, public host, slot swap +
  rollback-cancel).

## Inbound handling (backend) — live

`_handle_gateway_telemetry` and `_handle_gateway_status` are **wired to the app**
(`lifespan` in `main.py` gives `MQTTManager` a `telemetry_store`,
`db_session_factory`, `event_loop`, and `telemetry_persistence`). On each
telemetry message the handler:
1. Feeds the in-memory `TelemetryStore` (drives the live Socket.io stream and
   the running cost). The update is **marshaled onto the event loop** via
   `loop.call_soon_threadsafe` — the handler runs on the paho network thread and
   `asyncio.Event.set()` (used to wake stream consumers) is not thread-safe
   cross-thread (fixed 2026-07-06; regression test in `tests/test_mqtt_manager.py`).
2. Enqueues a raw sample for the `telemetry_readings` time-series table
   (buffered batch-flush in `services/telemetry_persistence.py`).
3. Persists authoritative session totals (`energy_kwh`, `peak_power_w`) to the
   active `charging_sessions` row and `current_power_w` to the plug.

Status messages update the gateway's `status` (and the reported `fw`) in the
DB — not `last_seen_at`, which only telemetry stamps (REC-09). Alarm
messages (`/alarms`) are ingested by `_handle_gateway_alarm` → persisted as
`gateway_events` and broadcast as the `gateway_alarm` Socket.io event
(2026-07-10).

> **Offline debounce + orphan bell gating (2026-10-20).** A real
> ONLINE→OFFLINE transition still flips `gateways.status` at once, so
> `gateway_is_live` and every start gate stay truthful. Its side effects — the
> driver "Charger connection lost" notice and the `plug_connectivity`
> `gateway_online:false` push — now wait `GATEWAY_OFFLINE_NOTIFY_DELAY_SEC`
> (default 120 s; `services/mqtt/status.py` `_deferred_offline_notice`) and
> fire only if the stored status is still OFFLINE then. Any `online` in the
> meantime — a real transition or a retained replay — cancels them (logged
> "Gateway back within offline-notice window - notice suppressed"); `<= 0`
> restores the immediate behaviour. The 2026-10-20 log forensic found 22 of
> 33 offline→online pairs reversing within 1 s, each one ringing a bell. On
> `online`, the orphan-OFF sweep still OFFs every plug without an ACTIVE
> session (minus mid-debounce queued charges), but the CPO `orphan_off` bell —
> already limited to a real OFFLINE→ONLINE transition — now also requires the
> plug's last-known `current_power_w >= ORPHAN_ALERT_MIN_POWER_W` (default
> 5 W). An idle plug's OFF only logs at INFO; a relay found ON with no session
> is still covered by the firmware's own `UNAUTHORIZED_ON` alarm.

> **Operator paging (F3, 2026-11-17, deployed 2026-11-19).** `UNAUTHORIZED_ON`,
> `THERMAL_CUTOFF`, `OVERCURRENT_CUTOFF` and `OTA_FAILED` also bell the
> tenant's CPOs (notification type `gateway_fault`, one per (gateway, plug,
> event) per `OPERATOR_ALERT_COOLDOWN_SEC`), and a gateway that stays offline
> pages the tenant's CPOs and all admins (`services/operator_alerts.py`).

> **Alarm handling by type.** `THERMAL_CUTOFF` and `OVERCURRENT_CUTOFF` are
> hardware faults (severity `critical`): the backend **finalizes** the plug's
> ACTIVE session (the firmware already force-OFF'd the relay) **and** auto-enters
> the plug into `MAINTENANCE` so no new session can start until an operator clears
> it (env `AUTO_MAINTENANCE_ON_CRITICAL_ALARM`). `OVERCURRENT_CAP` (fw ≥ 1.9.0) is
> a **soft/policy cap trip** — the car drew more than the operator-set per-plug
> current cap, below the P110's own hardware cutoff (severity `warning`): the
> backend **finalizes** the session (bills recorded energy, frees the plug,
> notifies the driver "Charging stopped — current limit exceeded") but keeps the
> plug **AVAILABLE** (a healthy plug is not taken out of service on every cap
> trip). `LOCAL_LIMIT_CUTOFF` (software agent only) is the agent's local
> kWh/duration watchdog trip — an expected end-of-session (severity `info`):
> the agent already cut the plug OFF over the LAN, so the backend **finalizes**
> the session (reason "limit reached: session hit its energy/duration limit")
> and keeps the plug **AVAILABLE**, same shape as `OVERCURRENT_CAP`.
> `UNAUTHORIZED_ON` neither finalizes nor maintenances (accountability
> signal). The finalize vs. maintenance decision uses two distinct sets
> (`_FINALIZE_ALARM_REASONS` ⊇ `_MAINTENANCE_ALARM_REASONS`) in `mqtt_manager.py`.
> `UNMETERED_CONSUMPTION` (severity `warning`) is likewise an accountability
> signal only — no session to finalize (none was ever started) and no
> maintenance flip (the plug itself is healthy) — but it additionally
> bell-notifies every CPO of the tenant (unlike every other alarm type here,
> which only reach the passive `gateway_events` feed); see the dedicated note
> above. The fw ≥ 2.8.0-direct diagnostics — `GATEWAY_BOOT` and
> `PLUG_RECOVERED` (severity `info`), `PLUG_UNREACHABLE` (`warning`) — never
> finalize, never enter maintenance and never bell-notify; see their note
> above.

There is **no Last Will & Testament configured on the backend client**; the
LWT/`offline` message is published by the *gateway* firmware.

## Firmware side (summary)

The ESP32 connects **directly over TLS to the public broker**
(`mqtts://mqtt.amphive.app:8883` as of fw 2.3.0; fw 1.3.0–2.2.x hard-code
a released address, see above; `AMPHIVE_DIRECT_MQTT=1`) as
soon as Wi-Fi is up — no overlay; esp-mqtt owns reconnection — validating the
broker cert against the embedded self-signed CA (chain + DNS/IP SANs; dates
unchecked, no clock needed). (The legacy `AMPHIVE_DIRECT_MQTT=0` build keeps
the microlink overlay + plaintext 1883 for comparison/rollback.) It publishes
`online` status (retained, with its `fw` version) + subscribes to its commands
and its retained plug roster (`/config`, fw ≥ 2.0.0-direct) on connect; runs a
dynamically adjustable
telemetry/watchdog loop (default 10 seconds, updated via `SET_INTERVAL`
between 500ms and 60000ms); parses commands with **cJSON** (topic/data
buffers 256/512 B, oversized/fragmented payloads dropped); enforces local
safety cutoffs (duration, energy, thermal/over-current via the plug's status
flags → publishes the alarm); and applies `OTA` updates via `esp_https_ota`
into a dual app-slot layout with bootloader rollback (refuses mid-session;
cancels rollback once it re-reaches the broker). See [FIRMWARE.md](FIRMWARE.md).

## Path A status

Path A has been exercised **end-to-end on physical hardware**: a real ESP32 +
P110 ran a billed session over MQTT with real telemetry. The remaining items are
verification-and-polish, not missing plumbing:

1. ~~Implement `_handle_gateway_telemetry`~~ **Done** — feeds `TelemetryStore`,
   persists session totals, and enqueues time-series samples (see above).
2. ~~Pass a `db_session_factory` into `MQTTManager`~~ **Done** (via `lifespan`).
3. ~~Replace the firmware Tapo driver stub with a real KLAP implementation~~ **Done**
   — the driver is now real KLAP v2, so `watts` is the plug's real `current_power`
   and `kwh` is a driver-side energy integrator (voltage/current are nominal/derived;
   the P110 reports neither).
4. ~~Firmware reported the raw lifetime energy integrator, so every session after
   the first overbilled~~ **Fixed + verified on-device 2026-07-06** — telemetry
   reports session-relative `kwh` (see the `kwh` note above); `mosquitto_sub` on
   the live broker showed `"kwh":0.0000` at each session start with the
   `session_id` echoed, and consecutive billed sessions (#77–79) each billed only
   their own energy.

See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) and
[FIRMWARE.md §4](FIRMWARE.md#4-tapo-driver--real-klap-v2-maintapo_protocolc).
