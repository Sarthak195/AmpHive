# AmpHive — Prioritized Improvement Roadmap

*Audit 2026-07-05 @ `78cffeb`. Ordered by (highest impact ÷ lowest effort).
Cross-references [TECH_DEBT.md](TECH_DEBT.md) items as `TD#n` and
[SECURITY.md](SECURITY.md).*

*Items tagged **[2026-07-06 audit]** come from the follow-up audit; only the
ones still open as of 2026-07-11 are listed (the audit's alarm-ingestion,
ledger-view, staleness, low-balance, and JWT-revocation findings had already
been fixed by the 2026-07-08…11 work — see the shipped sections below).*

---

## 2026-12-23 GitHub clean-up (built, not deployed)

Workflow actions moved to their current major versions, log handling hardened, and all 53 open code-scanning alerts read. None was exploitable as flagged. Two closed because the firmware path check is now written in the form the scanner recognises. Dependabot alerts and secret scanning are on since 2026-12-23.

- [ ] 51 code-scanning alerts are still open on purpose: dismiss them on GitHub with a reason, or leave them. Groups: log injection (the log formats escape control characters), token and plug-protocol hashing, a setting and a one-time demo password that are printed on purpose, and the service worker message (same origin only).
- [ ] Mako 1.4.1 (Dependabot alert, medium, Windows only, used by Alembic): raise it to 1.4.2 with the next full image build. The thin deploy refuses a changed `requirements.lock.txt`.
- [ ] The backend's and the frontend nginx's access logs record query strings, which can hold a Google sign-in code or a password-reset or verification token. Only server admins can read these logs. The fix belongs in `backend/Dockerfile` (the uvicorn command) and `frontend/nginx.conf`, so it needs a full image build too.
- [ ] `hide_parameters` does not cover the engines in `backend/migrations/env.py` and `backend/database/reset_db.py`, or values that Postgres quotes in its own error text.
- [ ] `flasher-exe.yml` and `uptime.yml` do not run on a pull request: start each once by hand after a change to them.

## 2026-12-23 Oracle follow-ups (built, not deployed)

Production moved to Oracle Cloud on 2026-11-29 (docs/IMPLEMENTATION_STATUS.md section 0j). The batch that repairs what the move broke is built and not deployed. All of this needs the owner: the SSH key, the Oracle console or the Cloudflare dashboard. Commands: docs/DEPLOYMENT.md, deploy/docs/oracle_server.md and the runbooks named below.

- [ ] Deploy the batch from a machine that holds `~/.ssh/oci_amphive`: code through `deploy.ps1`, server files through `sync_server_files.sh`.
- [ ] Replace the standalone `fw-nginx` container with the compose service (remove the old one first, same name), then check that a firmware URL on `:8443` still downloads.
- [ ] After the first start with the new volume, `chown` `plug_photos` to uid 10001 (deploy/docs/oracle_server.md), then upload, approve and view one photo.
- [ ] Upload one firmware image in the admin portal and OTA it to the gateway.
- [ ] Backups: create the private bucket and its write-only link, write `ops.env` (`ALERT_TO`, `BACKUP_UPLOAD_URL`), install the crontab, check that one run uploads, do a restore test and run `pull_backup.ps1` (deploy/docs/db_backup_restore.md). Until then the only backup is on the server itself.
- [ ] Alerts: force one health and one backup-freshness mail and see it arrive. The GitHub uptime check runs only once it is on `main` on GitHub.
- [ ] Speed: do the Cloudflare step in deploy/docs/cloudflare_and_mail.md and time the site again from India.
- [ ] Mail: give the domain an inbound path for `support@amphive.app` (same file) and send it a test from outside.
- [ ] Verify a real password-reset mail and a Google sign-in; neither is recorded as checked since the move.
- [ ] Gateway `8856a63a6f90` (last seen 2026-07-18) was flashed with fw 2.1.0, which dials a released Google address: USB-flash it before using it.
- [ ] Firmware follow-up (no reflash now): make OTA tolerate large TLS records (for example a partial HTTP download, or more free heap during OTA) so that any HTTPS host works and `:8443` is not needed.
- [ ] Optional: the unused public Oracle bucket `amphive-fw` still holds copies of the firmware images; delete it only if wanted.

---

## 2026-11-19 wave 4 R2 features (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)

Stacked on R1. Migrations `0051` to `0056` (one line, rechained at integration). Features, wiring and limits: docs/IMPLEMENTATION_STATUS.md section 0h. The items it closes are ticked in place below (the wave 3, wave 2 and wave 1 lists) with "(built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)". Shipped and open items:

- [x] DUR durable notice state: the F1 looks-full and C7 nearly_done / power_dropped notices are claimed once per session on the session row, F3 offline state, cooldown and re-check are durable on the gateway row, the fault cooldown is rebuilt from `gateway_events`, one notice per user per safety fault (migration 0051). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] C1 idle fee, opt-in per tariff, settled at finalize as an `idle_fee` ledger line, with the always-pushed `idle_fee_notice` (migration 0052, docs/IDLE_FEE.md). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] F8V vehicle profile (`GET`/`PUT /api/me/vehicle`) and the opt-in monthly insights email (migration 0053). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] F6R ready-by planner as ONE contiguous scheduled start (`GET /api/plugs/{id}/ready-by`, `POST /api/sessions/queue/ready-by`; no migration). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] C9 per-member price override and email invites for private groups (migration 0054). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] C8 reservation approval mode and the optional no-show fee (migration 0055, docs/RESERVATION_APPROVAL.md). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] C2 OCPP 1.6J central-system adapter, flag `OCPP_CSMS_ENABLED`, OFF in production (migration 0056, docs/OCPP_CSMS.md). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] Integration (`ccbd096`, `5fb3193`, `63169da`, `4fd4a70`): migrations rechained; C1 + C9 hold contract; member price in ready-by; idle terms on the member tariff preview; `group_invites` and `ocpp_id_tags` classified for export and closure; approval obeys current opening hours; `reservation_approved` always pushes; viewer route walk pinned. (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] Deploy R2 (migration deploy like wave 3, backend then frontend, backup first, rollback image = live code plus the six new migration files tagged `pre-<new sha>`). See docs/DEPLOYMENT.md "Wave 4 R2". OCPP stays off. Also deploys R1 (PR #156). (done 2026-11-20, deployed as d921ccd)
- [x] R2: the first CI run is the real check for every DB-gated test and the migration-vs-model check the lanes added (DUR 6, C1 6, F8V 3 including the concurrent-pass claim test, C9 4, C8's race test and its locking and SQL tests, C2 2 including the TestClient-in-a-worker-thread simulator test on an async engine; from the cross-review fix round: 3 no-show skip tests (holder removed from the private group, a current member still charged, a disabled holder), 1 OCPP-backed-gateway invite anchor test, and the extended export and closure assertions for the F8V columns); none ran locally (no database allowed). The WebSocket layer has run only under Starlette's TestClient, never under uvicorn. (done 2026-11-20, deployed as d921ccd)
- [x] R2: run `graphify update .` on main after the merge (no lane ran it in its worktree). (done 2026-11-20, deployed as d921ccd)
- [ ] R2 test-fake hazards for later lanes: a `MagicMock` session row fed through `_persist_telemetry` needs `full_notified_at`, `nearly_done_notified_at` and `power_dropped_notified_at` set to `None`, else the truthy mock silently suppresses the notices; any test that calls `begin_active_session` on a mocked db needs `patch.object(session_start, "member_price_override", AsyncMock(return_value=None))`; every `online` status now runs one `SELECT ... FOR UPDATE` on the gateway row, which breaks fakes that count results.
- [ ] DUR residual: after a restart the fault cooldown counts from the newest earlier `gateway_events` row of that fault (even one whose alert was suppressed), so a constantly recurring fault can wait up to about 2x `OPERATOR_ALERT_COOLDOWN_SEC` for its next page, once per restart. The fault itself is still in the events feed every time.
- [ ] DUR limits (accepted): the F1 detector's idle timers are in memory (a restart delays detection by up to `CHARGE_FULL_MINUTES`; the notice is not repeated); claim-before-notify means a crash, or a failed notify persist between the claim and the send, loses that one notice (a DB error on the claim fails open and sends it); delivery ordering relies on the single backend process (per-gateway asyncio.Lock); an offline still inside the debounce window at a restart, with no earlier alert on record, is never reported; an offline alert outstanding at the 0051 deploy gets no "back online" (the columns start NULL).
- [ ] C1 limits: (1) a car-side pause (scheduled charging, battery conditioning) can look full; the 15 minute minimum grace and the void on renewed draw limit this and the fee can be disputed, but a pause longer than the grace is billed as idle. (2) A car left on the bay after the session ends cannot be detected (relay OFF, 0 W) and is never charged. (3) SessionMonitor shows the plug's current terms, not the session's copied ones. (4) An unlimited session reserves the available balance, so a session that spends its whole hold on energy collects no idle fee. (5) The GST invoice has one energy line but its total includes the idle fee. (6) The void needs a live frame: a car that draws again only while telemetry is stale is not seen, so idle resumes after the gap (one live frame above the threshold voids the fee, which favours the driver). (7) The looks-full banner can still show the "unplug within N min" hint on a voided session. (8) A routine or scheduled run snapshots the plug's idle terms when the run starts, so a fee added or raised after the routine was saved is not shown again before each run (the driver sees it on the live screen and in the idle notice, and can dispute it). (9) The notice claim (`full_notified_at`) is stamped before `notify()`; a `notify()` that returns a failure now voids the fee, but a process crash between the claim and the send loses the warning while the fee still accrues and settles (disputable).
- [x] C1: bump `frontend/src/utils/legal.js` `LAST_UPDATED` for the Terms, Refunds and Charging Credit Terms edits (C1 and C8 both changed that copy; the lanes left it to avoid conflicts). (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113)
- [x] C1 nit: `resolve_idle_terms` catches every exception so the fee "never blocks a start", but a DB error raised inside the request's `AsyncSession` leaves the transaction aborted, so the next statement in `begin_active_session` fails anyway; the swallow only hides the root cause in the logs. (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113) The terms lookup now runs inside a savepoint (`begin_nested`), so a DB error rolls back only the savepoint and the start continues with no idle terms.
- [x] F8V: the data export and account closure now cover `users.vehicle_profile`, `monthly_insights_email`, `insights_email_month` (exported in the `account` block) and `insights_email_failures` (all four reset on closure), and each exported `group_memberships` entry carries the C9 `price_per_kwh_override`; `_USER_COLUMNS` in `test_account_closure.py` classifies every `users` column so the next one cannot slip past. (fixed 2026-11-20 on release/2026-11-19-r2, cross review, deployed 2026-11-20)
- [ ] F8V limits: email months are UTC buckets while the 09:00 trigger is local (they agree for IST around the 1st); claim-first means a crash between the claim and the SMTP send loses that month's mail (never duplicates); `INSIGHTS_EMAIL_EVERY_N_TICKS` is not in the compose files; the receipt makes one extra `GET /api/me/vehicle` (a failure silently keeps the standard factor).
- [ ] F6R limit: the ready-by finish can slip past T. The deadline is `max_duration_seconds = ready_by - planned_start`, counted by the firmware from the actual start, and a scheduled row may start up to `SCHEDULE_START_GRACE_MIN` (30 min) after `not_before` plus one reaper tick (60 s), so the run can end about 31 min after T. Possible follow-up without a migration: shorten `expires_at` for ready-by rows to `min(not_before + ttl, ready_by - required duration)` by passing an override into `queue_charge`'s row construction.
- [ ] F6R limits: the plan assumes constant power (the recent session or the rated power), so when the car draws less the run stops at the deadline with the energy target short; the planner does not avoid other drivers' reservations or schedules (the scheduled path refuses with the usual 409 `plug_reserved` / `plug_scheduled` instead of choosing another window); T is capped at 24 h ahead, so on a 25 h DST day a next-occurrence deadline can answer 400; preview and create are separate calls (the POST re-plans and re-validates).
- [ ] F6R nit: the unreachable message renders the earliest finish as bare HH:MM with no day, though it can be tomorrow, or more than 24 h ahead where any `ready_by` would itself be refused.
- [ ] C9 limit: `group_invites.group_id` is ON DELETE CASCADE, so deleting a group removes its invite rows and resets both the per-CPO and the global send counts (only a tenant that owns a claimed hardware gateway can use this; an OCPP-backed gateway no longer counts since the cross review). Moving the counts off the cascading table means changing the FK or the counting source.
- [ ] C9 limits: the `close_account` invite scrub is an unindexed scan on `email` and `accepted_by_user_id` (once per closure, bounded by the global cap of 50 invites a day); the user's accepted invites are not in the data export (the membership itself is, under `group_memberships`); addresses outside the masker's character class (non-ASCII local parts, quotes, `!`) cannot be invited by email (sharing the access code still works); the Signup page's Google button still lands on Home because no `returnTo` is passed there (an invitee reaches the invite through Login's `state.from`); the daily caps are check-then-insert and per CPO user, so two concurrent sends can overshoot by one; an override set while the group was private keeps applying if the group later becomes public (clearing is always allowed); "revoke during a session leaves it running" has no dedicated test.
- [x] C9 nit: `MemberPriceRequest.price_per_kwh_override` is now required and the model forbids extra keys, so a `PUT` with an empty body or a misspelled key answers 422 and changes nothing (explicit null still clears). (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113)
- [ ] C9 nit (open sub-item): a sub-cent value such as 0.004 passes `gt=0`, then `to_money` rounds it to 0.00 and stores a zero price (unchanged by batch 5; the tariff schema behaves the same way, parity, not a regression).
- [ ] C8 follow-ups: the no-show fee is not counted in CPO earnings, payouts or GST invoices; the driver copy (ReserveModal and both terms pages) hardcodes the 15 minute grace instead of reading `RESERVATION_NO_SHOW_GRACE_MIN`; "offline in the window" is inferred (no outage history table) from current gateway liveness, `plug_is_powered`, `powered_since`, and `GATEWAY_BOOT` / `PLUG_UNREACHABLE` / cutoff events; a holder refused at start by admission, a stale-telemetry gate or a failed ON publish still counts as a no-show unless a plug or gateway check fires; the opening-hours skip checks the hours at sweep time, not the hours in force during the window.
- [ ] C8: a holder who schedules a charge inside their own booking is not fined, but lazy expiry still releases the `booked` slot at `start_at` plus grace, so another driver can book over the rest of the window. Making scheduled-start admission mark the covering reservation as used belongs in `routers/sessions.py` and `session_start`.
- [ ] C8: narrowing a plug's opening hours does not cancel or flag existing `booked` and `pending` reservations outside the new hours (the no-show fee is skipped for them instead).
- [ ] C2 limits: simulator-only (no real EVSE quirks seen: transaction ids, meter start and stop, offline-queued StopTransaction); no default energy cap on an OCPP hold (no RemoteStop, so a cap would end billing while the charger kept delivering); a late StopTransaction on a session the backend already closed is logged with the unbilled kWh, not billed; a charger that stays connected but never sends StopTransaction keeps the session and the driver's whole-balance hold open until the driver's Stop, a time limit, or a disconnect (idle timeout 180 s, then the reaper after 300 s); MeterValues must arrive more often than the 300 s stale reaper or the session closes as "telemetry lost" (the central system sends no `ChangeConfiguration`); each MeterValues frame writes the session row (bounded by the per-connection rate limit).
- [ ] C2 limits: `_admit_and_begin` in `services/ocpp_adapter.py` copies the walk-up route's caller-side gates instead of sharing them (a new gate on the walk-up route must be added there too; the concurrent-cap and scheduled-start gates are not separately tested); another driver's scheduled QueuedCharge on an OCPP connector blocks StartTransaction though it can never fire there; a retried StartTransaction is idempotent only when connector, tag and meterStart all match; the handshake limiter counts successful handshakes too (10/60 per IP); the backing gateway of each charge point counts as an offline gateway on the status page and in admin health; idTags are per operator and a 409 on bind reveals the binding only to someone who holds the tag; a closed account's tag stays bound (Authorize and StartTransaction refuse it).
- [ ] C2: skip the MQTT publish in `finalize_charging_session` for `ocpp-*` gateways (today the publishes are inert because nothing subscribes; the lane reworded the docs instead of touching the shared lifecycle module).
- [x] C2 nit: the new modules (`routers/ocpp.py`, `services/ocpp_adapter.py`) are not in the `pyproject` mypy files list, so CI's mypy step never type-checks them (only the builder's one ad hoc local run did). (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113) Both are now in the pyproject mypy files list and type-check cleanly.
- [x] Cross review (fix round, 2026-11-20): the C8 no-show sweep skips a holder whose account is disabled or closed or who is no longer a member of the plug's private group; approval refuses (409, request stays `pending`) a plug in `MAINTENANCE` and a requester who lost access; `/refunds` section 4 describes the no-show fee and how to contest it; the receipt and session detail show the idle fee as its own line; an idle fee whose warning `notify()` could not record is voided; an OCPP-backed gateway no longer unlocks invite mail; the C9 tariff-preview test fixed (the integration broke it) with the idle terms pinned on the member preview. (fixed 2026-11-20 on release/2026-11-19-r2, deployed 2026-11-20)
- [ ] C8 (cross review): no self-service refund for a no-show fee. The fee's ledger row has `reservation_id` and no session, so `POST /api/sessions/{id}/dispute` cannot reach it; today a wrong fee is returned by `POST /api/admin/users/{user_id}/adjust-balance` after the driver emails support (the `/refunds` copy says so). Follow-up: a tenant-CPO refund of a `reservation_no_show_fee` row, capped at the row, a ledger line carrying the same `reservation_id`, once per reservation.
- [ ] C8 (cross review): removing a member (`routers/cpo/_groups.py`) or a member leaving (`routers/groups.py`) does not cancel their `booked` or `pending` reservations on that group's plugs and sends no notice. The no-show fee is now skipped for them, but the slot stays held until it lapses. Follow-up: cancel them with a `reservation_cancelled` notice in the same commit.
- [ ] C8 (cross review): a `pending` request that lapses unanswered at `start_at` expires silently (no notice to the driver). Not fixed in the fix round: `expire_lapsed_reservations` is an uncommitted bulk UPDATE inside callers' transactions (the start gate runs it under the plug lock), so a notice there could fire for a rolled-back flip, and a reaper-side notice has no "notified" marker to stop repeats; it needs a marker column (migration) or a RETURNING path that notifies after the caller commits, plus a new notification type (allowlist, prefs, SPA, docs).
- [ ] C2 + C9 (cross review): no per-tenant cap or rate limit on `POST /api/ocpp/charge-points` while `OCPP_CSMS_ENABLED` is on (the invite anchor no longer counts these gateways, so it is no longer an invite-mail amplifier). The invite caps still count from the cascading `group_invites` table (see the C9 limit above).
- [ ] C2 (cross review): uvicorn runs with its default `--ws-max-size` (16 MiB), so the 8 KiB OCPP frame cap is checked only after a whole frame is buffered. The Dockerfile CMD was out of scope for the fix round (no Dockerfile edits). Before ever enabling OCPP, pass `--ws-max-size 65536` (or close to `OCPP_MAX_MESSAGE_BYTES`) or front it with a proxy that enforces a frame limit (docs/OCPP_CSMS.md, SECURITY 8.14).
- [ ] C2 nit (cross review): `_admit_and_begin` in `services/ocpp_adapter.py` has no equivalent of the walk-up route's per-account `session_start_account_rate_limiter`, so a charge point holding a bound tag can start and stop sessions as fast as its 60/60 per-connection message limit allows (each stop sends an always-pushed `session_stopped` and writes session, ledger and receipt rows).
- [x] F8V nit (cross review): `INSIGHTS_EMAIL_EVERY_N_TICKS` is read with `os.getenv(name, "15")` in `services/session_reaper.py`, unlike the other wave-4 knobs that use the `or "x"` guard, so an empty value passed through by compose's `${VAR}` would raise at import instead of using the default. (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113) It now uses `os.getenv(name) or "15"` with `max(1, int(...))`.

---

## 2026-11-19 wave 4 R1 fixes (built 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)

Fix release, no migration (alembic head stays `0050_charge_routines`). The items it closes are ticked in place below (wave 3 and wave 2 lists) with "(fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)". Open items it leaves:

- [x] Deploy R1 (thin backend and frontend layers, backend first; no migration, no env vars, no VM steps). See docs/IMPLEMENTATION_STATUS.md "2026-11-19 wave 4 R1 fixes". (done 2026-11-20, deployed as d921ccd)
- [x] R1: the first CI run is the real check for the DB-gated tests the lanes added (export and closure collections, the routine row lock and unique-index savepoint test, the estimate history query); none ran locally (no database allowed). (done 2026-11-20, deployed as d921ccd)
- [ ] FX1 known limit: existing accounts that already hold an email-local-part `full_name` (earlier Google signups) are not rewritten (no backfill without a migration). Reviews hide it via the display rule, but CPO screens (initials for a viewer) and the invoice Bill To still show that stored value.
- [ ] FX1 known limit: closure deletes stored photo objects in a background task after the response; a failed deletion is logged and leaves an unreachable orphan object (the row is gone, so it is never served). `_author_display` also hides a genuine one-word name equal to the email local part or its first segment (for example "Ada" with ada@x.com), by design.
- [ ] FX1 note: the viewer invoice JSON still carries `driver_user_id` (an integer, as `GET /api/cpo/invoices` already gives viewers).
- [ ] FX2 known limit: `disable_closed_routines` filters `charge_routines` by `plug_id`, which has no index (tiny table, runs only on a CPO hours edit; an index needs a migration).
- [x] FX2 known limit (found at integration): a CPO hours edit flushes the plug UPDATE, then updates routine rows, while a materialize tick locks the routine row and then the plug row FOR UPDATE. If both hit the same routine in the same instant, Postgres aborts one as a deadlock (by analysis, not reproduced: a 500 on the edit, or a tick that retries next minute). Rare (the tick holds the routine lock for milliseconds, only around an occurrence); fix by locking routines before touching the plug if it is ever seen. (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113) One global lock order now holds: the plug row before `charge_routines` rows; the materialize tick locks the plug first, then the routine with SKIP LOCKED. Concurrent ticks on one plug now queue behind the plug lock instead of skipping (still one row).
- [ ] Lock-order limits left open by batch 5 (all rare, all existed before; batch 5 fixed only the plugs vs charge_routines cycle): (1) plug vs queued charge: the CPO plug PATCH holds the plug then `cancel_pending` updates a WAITING `queued_charges` row, while `reap_queued_starts_once` locks the queued charge, then the user, then the plug (AB-BA if both hit one row in the same instant). (2) plug vs user: the tick holds the plug FOR UPDATE and its QueuedCharge INSERT takes an FK key-share on the users row, while the reaper and `create_routine` lock the user FOR UPDATE then need the plug. (3) account closure vs tick: `close_account` locks the users row FOR UPDATE and later deletes the user's `charge_routines` rows, while the tick holds a routine row and its QueuedCharge INSERT takes an FK key-share on that users row (a closure that loses answers 500 and can be retried; a tick that loses retries next pass). A fix would lock the routine rows before the users row in `close_account`.
- [x] FX2 nit: the outage-expiry copy "Power didn't return in time" still contains an em-dash (existing copy that tests assert); replace it and the tests together. (fixed 2026-11-20 in batch 5, PR #161; deployed 2026-11-21 as 61b7113) The copy is now "Power didn't return in time, so your queued charge expired."
- [ ] FX3 known limit (accepted): the routine-deleted start-notice fallback is in memory (`SessionReaperService._routine_starts`); a backend restart inside that one-tick window, with the routine deleted in it, still loses the notice.
- [ ] FX3 rollback caveat: an older backend reading prefs saved with the new toggle keys fails validation and falls back to defaults (quiet hours off) until the user saves again. No data loss.
- [ ] Flakes seen once under parallel lane load, passed on rerun: `tools/tests/test_ocpp_bridge.py::test_restart_closes_orphaned_transaction`, and one unidentified frontend test.
- [x] FX2 x FX3: a routine an hours edit turned off sends nothing after its one start notice (`test_hours_edit_disabled_routine_sends_nothing_after_its_one_start_notice`); FX3 nit (a collapsed `with` statement in `test_queued_charge.py`) fixed at integration. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)

## 2026-11-19 features wave 3 (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)

- [x] C10 gateway commissioning checklist (`GET /api/cpo/gateways/{id}/selftest`, CPO gateway Diagnostics drawer). (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C3 pre-start charge estimate in the charge setup modal (`GET /api/plugs/{id}/estimate`), clamped by plug hours. (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C7 notification preferences and quiet hours (push toggles for session_started, nearly_done, power_dropped). (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C4 plug opening hours, max session length, amenities and access note. (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C5 recurring weekly charge routines. (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] Integration: a routine start sends only `routine_started`; the estimate applies the plug-hours clamp; no nearly_done / power_dropped after F1 judged the car full; the plugs/cpo import cycle; selftest labels masked for a viewer. (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] Deploy wave 3 (migration deploy 0048 to 0050). Done 2026-11-19: PR #153, merge 0047a2b, prod alembic 0050_charge_routines; see docs/DEPLOYMENT.md "Features wave 3".
- [x] Deploy wave 4 (R1 + R2, migration deploy 0051 to 0056, plus fw 2.10.0-direct). Done 2026-11-20: PRs #156 (254a542), #158 (7fd62bb) and #157 (d921ccd), prod backend and frontend d921ccd, alembic 0056_ocpp_charge_points, OCPP off; gateway 1cc3abb4fb54 OTA'd to 2.10.0-direct (release 7); see docs/DEPLOYMENT.md "Wave 4 R2".
- [x] C10: live Wi-Fi signal on the commissioning checklist: fw 2.10.0-direct adds `wifi_rssi` to at most one telemetry frame every 5 min (telemetry, not the retained status message, which the backend treats as a reconnect); the backend holds it in memory and the checklist labels it live, falling back to the boot value. Done 2026-11-20: 2.10.0-direct OTA'd to the field gateway `1cc3abb4fb54` (release 7, 17:15Z); the checklist passes 6 of 6 and shows the signal as live.
- [x] C10 nit: `check_firmware` reported "Running X, the newest release" even when the gateway is ahead of every active release (a dev build). It now passes with "newer than the newest release (X)". (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C10 nit: the checklist's `run()` had no cancellation or sequence guard. The component now ignores any response that is not from the latest request. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C3 nit: the estimate route's own validation was untested. Route validation is now tested over HTTP, plus a DB-gated history query test (runs only in CI). (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C7 x scheduled start: a one-off scheduled or outage-queue auto-start sent no push in quiet hours (`queued_charge_started` was info and not allowlisted, unlike `routine_started`). Added to `ALWAYS_PUSH_TYPES`; `rate_changed` deliberately stays muted by quiet hours (forward-only info; the always-pushed `session_stopped` receipt carries the totals). (fix round 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C4 x scheduled create: `POST /api/sessions/queue` with `not_before` now refuses a closed slot with 409 `plug_closed` (same clamp as a start); routine create and a PATCH that changes days, start time or turns it on refuse a start time that is closed on any selected day. (fix round 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C4 nit: an outage row that expires while the plug is closed now says "The charger was closed until your request expired."; a CPO opening_hours edit disables enabled routines whose start is now closed on a selected day (pending queued row cancelled) and notifies each owner once with `routine_disabled`. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C7: push toggles (default on) for `rate_changed`, `plug_available`, `reservation_booked`, `reservation_started` and the `queued` creation confirmation; `reservation_cancelled` and `reservation_ahead` are warnings and always push. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C7: the nearly_done / power_dropped once-per-session dedupe is durable (`charging_sessions.nearly_done_notified_at` / `power_dropped_notified_at`, migration 0051); a persisted `full_notified_at` also keeps both quiet after a restart. (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [x] C7: a plain queued (non-routine) auto-start sent both `queued_charge_started` and `session_started`. The queued-start sweep now always passes `announce_start=False`, so each start path sends exactly one start notice: direct `session_started`, queued or scheduled `queued_charge_started`, routine `routine_started`. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C7 nit: the docs said quiet hours use "the charger owner's" / "the user's tenant" zone, which is wrong for drivers (created with `tenant_id` NULL, so always `pricing.DEFAULT_TZ`). Docs and the component comment corrected at integration; the behaviour is unchanged. (built 2026-11-19 on release/2026-11-17-w3, deployed 2026-11-19)
- [x] C4 nit: `hoursPatch` (CpoChargers) re-sent `opening_hours` on every save because JSONB returns keys in a different order. It now compares windows field by field. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C5 known limit: `gate_notified` cleared only when a row was actually queued. It now re-arms on the next materialize pass that finds the queued-charging gate on, whether or not that occurrence is queued, so a second outage is noticed. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C5 test gap: a local test now pins FOR UPDATE SKIP LOCKED on the routine select of both per-routine passes, and DB-gated tests cover the routine row lock and the unique-index savepoint branch (the DB-gated ones run only in CI). (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C5 + C7 edge: a routine deleted (or its pending row link cleared) between the reaper's start and the settle pass got zero start notices. The reaper now remembers routine-owned starts in memory and, when settle finds no routine linking the row, sends the held-back `queued_charge_started`. A backend restart inside that one-tick window still loses it (accepted). (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] C5: the personal data export did not list charge routines. The export now also lists charge routines, promo redemptions, plug reviews and photos the user wrote, queued charges and capacity requests; closure also deletes plug reviews and plug photos (rows, and bucket objects best-effort) and clears `notification_prefs`. No migration. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)

## 2026-11-17 features wave 2 (built 2026-11-17 on release/2026-11-17-w2, deployed 2026-11-19)

- [x] F1 charge-complete detection: "looks fully charged" notification and opt-in auto-stop. (built 2026-11-17 on release/2026-11-17-w2, deployed 2026-11-19)
- [x] F10 read-only CPO viewer role (`cpo_viewer`, demo login seed). (built 2026-11-17 on release/2026-11-17-w2, deployed 2026-11-19; demo viewer seeded 2026-11-19 on tenant 1, credentials kept outside the repo)
- [x] F7 personal read-only API token and `GET /api/me/meter` (Home Assistant, evcc). (built 2026-11-17 on release/2026-11-17-w2, deployed 2026-11-19)
- [x] F12 promo codes (CPO issue/list/disable, driver redeem, funded from the offline top-up pool). (built 2026-11-17 on release/2026-11-17-w2, deployed 2026-11-19)
- [x] OCPP 1.6J read-only virtual charge-point bridge (`tools/ocpp_bridge`). (built 2026-11-17 on release/2026-11-17-w2, deployed 2026-11-19)
- [x] Deploy wave 1 + wave 2 (migration deploy 0044 to 0047). Done 2026-11-19: wave 1 (63f41b7) then wave 2 (3e7d26c), prod alembic 0047_promo_codes; see docs/DEPLOYMENT.md "Features wave 2".
- [x] F1 known limit closed (wave 4, lane DUR, migration 0051): the "looks full" notice is claimed once per session on `charging_sessions.full_notified_at`, so a backend restart no longer repeats it. The detector's idle timer is still in memory: a restart delays detection by up to `CHARGE_FULL_MINUTES`, after which the banner and an opted-in stop still run, without a second notice. (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [ ] F1 known limits: detector timing is in memory (a restart delays detection; the notice itself is deduped on the session row since 0051); car-side scheduled charging or a long mid-charge pause can look full (why the stop is opt-in); firmware < 2.8.0 may publish a failed-poll frame that is indistinguishable from a real 0 W; a limit stop and a "looks full" notice can both fire on the same frame (rare).
- [x] F10 follow-ups: pending plug photos stay hidden from a viewer (explicit `is_cpo_viewer` check in `get_plug_photo_image`, decision kept; `GET /api/cpo/plug-photos` gives a viewer approved photos only); `GET /api/sessions/{id}/invoice` gives a `cpo_viewer` an existing invoice of its own tenant (never issues; Bill To masked via `redact_name_for` / `redact_for`); missing, foreign-tenant and not-yet-issued all answer the same 404. Promo `code_hint` is hidden from a viewer. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] Public plug reviews: `_author_display` shows the first word of `full_name` only when it is a real name, else "AmpHive driver"; a Google signup without a name claim now stores an empty `full_name` instead of the email local part. (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)
- [x] F7 known gaps: the legacy sid-less `/api/auth/logout` fallback and an admin role change or disable left API tokens live. Fixed in the review fix round (both now call `revoke_user_api_tokens`; the email-verification bump deliberately does not).
- [ ] F7: add a screenshot to docs/HOME_ASSISTANT.md once it runs against prod.
- [x] F1 review fix: a failed opted-in auto-stop is now retried on later idle frames (at most once per 60 s, only while ACTIVE and opted in); the "looks full" notice no longer claims the session is stopping.
- [x] F12 review fix: a sub-cent promo amount returns 400 (was a 500 after 5 retries); only a code-hash collision is retried.
- [x] F10 review fix: gateway log text is hidden from a viewer (firmware WARN lines carry the home SSID and broker URL).
- [x] DB-gated enum drift check in `backend/tests/test_migrations.py` (pg_enum labels equal the model enums after `alembic upgrade head`).
- [x] F10, before seeding a public viewer: `GET /api/sessions/{id}/invoice` answered a viewer 403 for another tenant's session but 404 for a missing one (existence oracle). Fixed: a viewer always gets the missing-session 404, before any lookup. The private-plug reads (`/api/plugs/{id}` and its sub-reads, `/api/plugs/{id}/reservations`) now give a viewer their missing-plug 404 instead of 403 too.
- [x] F10, before seeding a public viewer: driver full names were shown unmasked to a viewer (reservations `user_name`, group members `full_name`). Fixed: initials ("S. J.") via `redact_name_for`.
- [x] F10, before seeding a public viewer: plug LAN addresses (`local_ip`) were shown to the viewer by `GET /api/cpo/plugs`. Fixed: null for a viewer, with plug coordinates, gateway `vpn_ip` and promo `code_hint`; `mask_pii` also scrubs IPv4 addresses and code tails in audit details.
- [x] F10 review fix (round 2): the promo hint in a redeemed top-up's note ("Promo code ...XXXX") and a driver problem report's text in `GET /api/cpo/events` `detail` are masked for a viewer; an IPv4 address ending a sentence is masked too.
- [x] Pre-existing, found in the F10 review: `POST /api/plugs/{id}/report` broadcast its `GatewayEvent.detail` (the driver's free-text description) over `gateway_alarm`, which reaches every signed-in socket of every tenant. Fixed: the broadcast carries the category only; the full text stays in the stored event for the tenant's `GET /api/cpo/events` (the CPO console only uses the broadcast as a refetch trigger).
- [x] OCPP review fix: the reconnect backoff resets after a healthy boot, a StopTransaction the CSMS keeps refusing is closed locally after 3 CallErrors, a Heartbeat CallError keeps the link, and StartTransaction goes before the Charging status; `backend/tests/test_meter_ocpp_contract.py` pins the meter contract.
- [ ] OCPP bridge: run it against the real `GET /api/me/meter` and a real CSMS (F7 is live since 2026-11-19).

## 2026-11-17 features wave 1 (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)

- [x] F2 per-session power curve (`GET /api/sessions/{id}/telemetry`, SessionPowerCurve). (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] F8 insights: 12-month series and estimated CO2/petrol impact on the driver Dashboard, CPO Dashboard and receipt. (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] F3 operator alerts for an idle gateway going offline and for safety faults (bell, push, optional email). (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] F4 diagnostics UI (gateway Logs drawer, admin Logs tab, CPO audit page). (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] F5 memory-eviction visibility: admin health console (`/admin/health`) and host cron alerter. (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] F6 one-tap cheapest-window scheduled start. (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] F11 public network status (`GET /api/status`, Network status panel on `/map`). (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19)
- [x] Install the F5 host cron on the VM (`check_host_health.sh`, see docs/DEPLOYMENT.md "Features wave 1"). Installed 2026-11-19, forced test alert delivered.
- [x] F3 durable state (migration 0051): `gateways.offline_notified_at` and `last_operator_alert_at` are decided under the gateway row lock, so a restart neither repeats the offline alert nor drops the back-online follow-up, and the pending "still offline" re-check is re-armed at startup (`rearm_offline_rechecks`). The offline flag only counts while the gateway has not been seen since, so a telemetry heal that skips the back-online follow-up cannot swallow the next outage. The per-(gateway, plug, event) safety-fault cooldown is rebuilt after a restart from the `gateway_events` rows. Ordering race closed (an online stored first suppresses both messages; a per-gateway lock delivers "back online" only after the offline fan-out). The driver of the session a cutoff finalized gets only the cutoff notice (`session_stopped`, always pushed), not also the `gateway_fault` bell. (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [ ] F3 known limits (after wave 4 lane DUR): it still cannot alert on the app itself being down; the residuals (about 2x fault cooldown once per restart, single-process ordering, an offline inside the debounce window at a restart, an alert outstanding at the 0051 deploy) are listed in the wave 4 R2 section above.
- [x] F8 deferred: vehicle profile (per-driver km/kWh and petrol price) and a monthly insights email (lane F8V, migration 0053). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [ ] Deferred from F8: tenant-local months for CPO-side series if ever needed (months for the driver series and the email stay UTC).
- [x] F6R: ready-by-T planner shipped as a single contiguous scheduled start (no PAUSED state, no split windows, no re-energizing; the earlier concern is why it was built this way). (built 2026-11-19 on release/2026-11-19-r2, deployed 2026-11-20)
- [ ] F6R known limit: the plan assumes constant power (recent session or rated); the run stops at the deadline if the car draws less, so the energy target may be short; the finish can slip up to about 31 min past T (see the wave 4 R2 section above).
- [ ] Optional F11 follow-up: a free Cloudflare Cache Rule for `/api/status` (Eligible for cache, edge TTL 60 s). A dashboard setting, not done.
- [x] F11 "Share network status" printable QR on the CPO Chargers page (opens the driver origin's `/map`). (fixed 2026-11-19 on release/2026-11-19-r1, deployed 2026-11-20)

---

## OPEN, 2026-11-15 known limits (fix batch follow-ups)

*Low severity. U0-U6 are from the 2026-11-15 review and were NOT independently verified; F10 is a known false-alarm class.*

- [x] U0: queued-charge auto-start does not pass the driver's own covering reservation, so it stays BOOKED during the session (`backend/services/session_reaper.py:752`). Fixed 2026-11-16 (deployed in ac00d46): queued/scheduled auto-start now passes the owner's covering reservation to `begin_active_session` (same path as `POST /api/sessions/start`), so it becomes FULFILLED and linked to the session.
- [x] U1: CPO dashboard revenue ignores approved refunds and disagrees with the Earnings page (`backend/routers/cpo/_analytics.py:99`). Fixed 2026-11-16 (deployed in ac00d46): today and all-time `revenue_coins` now use `payouts.sum_completed_session_coins` (coins spent minus approved refunds, same as Earnings). Follow-up 2026-11-17 (branch chore/followups-2026-11-17, deployed 2026-11-19): today's energy and session count now use `ended_at` like the revenue, and the 30-day chart (`/api/cpo/analytics/revenue`) nets approved refunds, each on its own session's day (never negative; the series agrees with Earnings for the same sessions). Residual: the chart's today bar can differ from the Today KPI when a session crosses local midnight (the chart keys on `started_at`) or a refund approved today belongs to an earlier session (the KPI takes it off today, the chart on that session's day).
- [x] U2: offline top-up `created_at` is transaction-start time, so one queued behind a payout can precede the new watermark and escape deduction (`backend/routers/cpo/_topups.py:133`). Fixed 2026-11-16 (deployed in ac00d46): `created_at` is now set from the app clock under the tenant row lock, floored at the watermark read under that lock, the same lock and clock `cpo_request_payout` uses, so each top-up is deducted exactly once.
- [x] U3: GST invoice line shows the last-segment rate, so energy x rate does not foot for time-of-day sessions (`backend/services/invoices.py:193`). Fixed 2026-11-16 (deployed in ac00d46, no migration): lines show an effective rate (total / energy), so energy x rate foots the total. Adds `effective_rate_coins_per_kwh` to the API line item and a trailing CSV column; the old `rate_coins_per_kwh` is kept. Known limit: after an approved dispute refund the effective rate is net.
- [x] U4: tenant-less users (platform admin, tenant-less CPO) match `tenant_id IS NULL` and can see and operate on unclaimed gateways and plugs (`backend/routers/cpo/_gateways.py:60`). Fixed 2026-11-16 (deployed in ac00d46): tenant-scoped `/api/cpo` routes use the shared `require_cpo_tenant` dependency, which returns 400 "You are not associated with a tenant." before any query. Open without a tenant: setup, profile, firmware-releases, payout mark_paid and cancel.
- [x] U5: disputes page enriches from only the 200 newest sessions, so older disputes show blank driver, cost and charger (`frontend/src/pages/cpo/CpoDisputes.jsx:101`). Fixed 2026-11-16 (deployed in ac00d46): `GET /api/cpo/disputes` now joins and returns `user_email`, `session_cost_coins`, `plug_name`; the page no longer calls the 200-session lookup. Deploy backend before frontend.
- [x] U6: telemetry flush re-buffers the whole batch on a non-connection error, so one bad row blocks history persistence (`backend/services/telemetry_persistence.py:185`). Fixed 2026-11-16 (deployed in ac00d46): on a data error (IntegrityError, DataError, bind-time StatementError) the batch is retried row by row in savepoints, bad rows are dropped and counted (`_bad_rows_dropped`); connection or DB-down errors still re-buffer the whole batch.
- [x] F10: the unmetered-consumption cross-check can raise false (and large) alarms for the trailing interval of a session (`backend/services/mqtt/telemetry.py:652`). Fixed 2026-11-16 (deployed in ac00d46): the backend cross-check ignores the session's trailing slice, capped at peak_power_w x (ended_at - last session frame + `UNMETERED_SESSION_TAIL_SLACK_SEC`, default 15 s); energy after the session end still alarms. Known limit, checked 2026-11-17 and left as is: the firmware's own one-shot UNMETERED_CONSUMPTION report has the same tail gap in theory, but a read-only prod query found 22 real sessions since 2026-10-01 (peak 756 W) and 3 UNMETERED events; the only firmware-sourced one (event 81, 3.149 kWh) came 7 days after the previous session (real offline use), and event 83 (116 s after a session end) is the backend tail this fix covers. The firmware's tail is about peak power x one poll (756 W x 10 s = about 2 Wh against its 10 Wh threshold), so it can only trip near 3.6 kW with lagging plug counters. Change the firmware only if a firmware-sourced alarm ("Plug consumed an estimated ...") shows up within a minute of a session end.
- [x] instant open (2026-11-16, deployed in ac00d46): service-worker app shell (cached index.html and hashed assets, revalidated on every open, kill switch) plus uid-tagged localStorage data snapshots shown dimmed and labelled "last saved" until refreshed. See docs/DEPLOYMENT.md "Service worker and instant open". Follow-up: the `/sw.js` comment in `nginx.conf` still says push only. Fold it into the next real `nginx.conf` change: any edit to that file forces a full frontend image build (the thin deploy refuses it), too costly for a comment.
- [x] firmware: wake the telemetry poll loop on SET_INTERVAL so a reopened session gets fast data at once (fw 2.9.0-direct, OTA'd 2026-11-15; verified on session 128 2026-11-16: first fast reading 2.6 s after start, then every 1.5 s)
- [x] boot: render from the cached user while `/api/auth/me` revalidates, so the route chunk and its data calls no longer wait for `/me` (PR #146, deployed 2026-11-16). Remaining floor from India: index.html plus one API round trip through Cloudflare to us-west1, about 2 to 3 s on a phone.

---

## OPEN — 2026-08-04 reliability & integration backlog

*Surfaced by two prod incidents on 2026-08-04 (activating the DB
privilege-separation crash-looped the backend; the admin-uploaded firmware
would not OTA to the real gateway) plus a follow-up reliability sweep. Common
theme: all are the "passes CI / passes unit tests, fails the first time it hits
real infra or hardware" class — CI validates logic and bytes, not "does asyncpg
accept this SQL against a live DB" or "can a constrained ESP32 finish a 1 MB TLS
download through the proxy". Both incidents are RESOLVED (fix PRs #107/#108
merged+deployed; DB separation is live and proven; 2.5.0 OTA repointed to GCS);
the items below are the follow-ups so they don't recur. Security audit from the
same day is fully remediated — see [SECURITY.md](SECURITY.md) §"2026-08-04"; not
repeated here.*

- [x] **OTA upload feature is unreliable for real devices — keep OTA on GCS.**
      (Moot since 2026-11-29: Google storage is gone. The cause was large TLS
      records; images are served by `fw-nginx` on `:8443` and the upload goes
      to the server's disk in the 2026-12-23 batch.)
      **DONE 2026-08-11** (deploy + IAM grant pending): the upload endpoint now
      publishes the `.bin` to `gs://amphive-fw` (keyless, via the VM
      service-account identity — `backend/services/firmware_publish.py`) and
      registers the public `storage.googleapis.com` bucket URL, replacing the
      self-hosted `FileResponse`. **One-time infra prereq before it works in
      prod:** grant `roles/storage.objectCreator` on `gs://amphive-fw` to the
      compute SA — see `deploy/docs/ota_image_publishing.md`.
      **(High — recurs on every UI upload.)** The admin firmware-**upload**
      path self-hosts images at `GET /api/firmware/images/{file}`
      (`backend/routers/firmware_images.py:46`, Caddy→nginx→FastAPI
      `FileResponse`); the release URL is minted from
      `PUBLIC_API_ORIGIN||FRONTEND_ORIGIN` (`backend/routers/admin.py:1163`).
      A real ESP32 cannot finish that download — the TLS stream breaks mid-way
      (`esp-tls-mbedtls: read error :-0x7100:` → `download failed/incomplete`),
      even though curl fetches a byte-identical image. **Compounding:** the
      `firmware_images` volume + `PUBLIC_API_ORIGIN`/`FIRMWARE_IMAGE_DIR` env are
      NOT shipped by `deploy.ps1` (it ships only `backend/`+`frontend/`), so an
      uploaded `.bin` is also non-persistent — it vanishes on the next redeploy
      and 404s. Every historically-successful OTA used `gs://amphive-fw`.
      **Fix:** make the upload endpoint push the image to GCS and register the
      GCS URL (or, if keeping self-host, verify the volume+env are on the VM AND
      tune nginx/Caddy for large streamed downloads AND validate against a real
      device). Until fixed, publish via `deploy/scripts/publish_firmware.ps1`
      and point releases at the bucket. (2.5.0-direct release row was repointed
      to GCS by hand as the immediate unblock.)

- [x] **Least-privilege role has no test/boot coverage — add the guardrail that
      would have caught the crash.** **DONE 2026-08-11:** the boot check is now a
      transactional zero-row `UPDATE` write-probe (rolled back — proves the DML
      grant, changes nothing) instead of `SELECT 1`, so an incomplete grant
      crash-loops fast; and a DB-gated live test now runs real
      INSERT/UPDATE/DELETE + `nextval` **as** the provisioned role
      (`backend/tests/test_privilege_separation_live.py`).
      **(Med — highest leverage.)** Every
      DB-gated test connects as the Postgres owner/superuser (all the
      `DROP TABLE IF EXISTS alembic_version` fixtures), and the runtime-role
      boot check is only `SELECT 1` (`backend/database/db.py:271-272`), so
      NEITHER CI NOR startup ever exercises `amphive_app`. That's exactly why
      the `format()`/asyncpg provisioning bug reached prod, and the fix
      (`cast(:x AS text)`, `db.py:190-199`) still has no automated coverage.
      **Fix:** add a DB-gated test that provisions the role against a live
      Postgres and then does INSERT+UPDATE+DELETE+`nextval` **as `amphive_app`**;
      change the boot check to a transactional write-then-rollback.

## OPEN — 2026-08-18 production-readiness audit follow-ups

*Everything the audit could safely fix in code is done (see
[SECURITY.md](SECURITY.md) §"2026-08-18"). These are the residue: operator
actions, and two deliberate deferrals.*

- [x] ~~**Hand-edit the live Caddyfile** for the new headers.~~ **NOT
      REQUIRED on this deployment — verified 2026-08-18.** The standing
      caveat (carried since the 2026-08-04 audit) assumed the live Caddyfile
      contained the `header` block that `deploy/relay/deploy-relay.sh`
      generates, which would SET (replace) nginx's security headers for the
      named domains and therefore mask any change shipped in
      `frontend/nginx.conf`. It does not. The live file is four lines — two
      `reverse_proxy frontend:80` blocks and nothing else:

      ```
      amphive.app, cpo.amphive.app { reverse_proxy frontend:80 }
      136-117-94-209.sslip.io      { reverse_proxy frontend:80 }
      ```

      So **every** security header on prod comes from nginx and passes straight
      through Caddy, and a normal `deploy.ps1` delivers header changes.
      Confirmed after deploying: `Permissions-Policy`, CSP `frame-ancestors` +
      `object-src`, `server_tokens off` and gzip are all live, and http->https
      still works because Caddy's automatic HTTPS handles the named domains
      without an explicit `redir`. The generator's warning stays accurate for a
      *fresh bootstrap* (where it does write a header block), which is the case
      it was written for — but it should not be repeated as a blocker for
      routine deploys.
- [x] **Verify a real password-reset / verification email still arrives.** (superseded 2026-12-23: outgoing mail moved to Gmail SMTP in the Oracle move, so this is re-opened in "2026-12-23 Oracle follow-ups")
      Original note: the no-SMTP console fallback now REDACTS the message body by default (it was
      printing live single-use account-takeover tokens into the logs). Prod has
      `SMTP_HOST` set so nothing should change, but confirm a real send after
      deploying rather than assuming.
- [x] **Containers still run as root.** **DONE 2026-11-16: DEPLOYED** (backend runs as uid 10001 with `cap_drop: ALL` + `no-new-privileges`; deployed as a thin layer, not `deploy.ps1`, see docs/DEPLOYMENT.md "Non-root containers"). Was: CODE READY 2026-11-16 (branch b1116/nonroot-containers), needing the infra deploy in docs/DEPLOYMENT.md "Non-root containers" (uid/gid 10001, `cap_drop ALL` + `no-new-privileges` on backend, hand-apply compose, chown `firmware_images`, full image rebuild via `deploy.ps1`; frontend, db, mqtt and caddy intentionally unchanged). Earlier history: DEFERRED, not forgotten: the 2026-08-04
      batch built non-root + `cap_drop` and reverted it because `deploy.ps1`
      ships only source (it cannot apply the compose half) and the live
      root-owned `firmware_images` volume must be chowned first. Needs a
      dedicated infra deploy, not a bundle. (`backend/Dockerfile`,
      `agent/Dockerfile` still have no `USER`.)
- [x] **`python-jose` -> PyJWT.** Done 2026-11-15: `backend/services/auth.py`
      and the auth tests now use PyJWT (`import jwt`, HS256, `jwt.PyJWTError`).
      python-jose PYSEC-2026-4298 (no fixed release) and its `ecdsa` dependency
      PYSEC-2026-1325 are gone from the lock (`rsa` and `six` went with them), and
      CI's pip-audit no longer carries any `--ignore-vuln`. Tokens minted by
      python-jose still decode (`backend/tests/test_jwt_compat.py`), so the
      deploy does not sign anyone out.
- [x] **`users.email` uniqueness is byte-exact, not case-insensitive.** **DONE 2026-11-16 (deployed in ac00d46):** migration 0043 adds the case-insensitive unique index `uq_users_email_lower` on `lower(email)` (idempotent; the byte-exact unique is kept). Prod was checked 2026-11-16 and has 0 case-variant duplicates, so it cannot fail there; on a DB with duplicates it aborts loudly. Original note follows.
      `models.py` has a plain `unique=True` while every lookup uses
      `func.lower(User.email)`. Application code has normalised to lowercase
      since early on, so a case-variant duplicate almost certainly does not
      exist — but if one did, `scalar_one_or_none()` on login would raise
      `MultipleResultsFound` -> 500. Deliberately NOT fixed here: the correct
      fix is a functional unique index, expression indexes reflect poorly
      through `compare_metadata` (which `test_migrations.py` gates on), and a
      migration that can fail on real data is exactly the startup-migration
      hazard this file warns about below. Check first with:
      `SELECT lower(email), count(*) FROM users GROUP BY 1 HAVING count(*) > 1;`
- [x] **Gateway-ID squatting is still possible on the legacy manual path.** **DONE 2026-11-16 (deployed in ac00d46):** `POST /api/cpo/gateways` is now admin-only (403 for a CPO, which also closes the "already exists" oracle); CPOs onboard by claim code (admin inventory mint, then CPO claim, SECURITY.md section 8.8). Original note follows.
      `POST /api/cpo/gateways` lets any CPO register any not-yet-registered
      `gateway_id`, and a MAC is not a secret. Severity is limited because the
      squatter still receives no telemetry unless an operator also provisions
      that gateway's broker credentials to them (`add_gateway_user.ps1`), and
      the claim-code path is enumeration-safe by design. The fix — retire the
      manual path in favour of claim codes — is a product decision, not a bug
      fix.
- [x] **Backups have no alerting.** **DONE (stale entry):** backup alerts have been live since 2026-11-15 (alert block in `backup_db.sh` plus the `check_backup_fresh.sh` cron; a test alert was delivered). Original note follows. The nightly cron writes only to
      `~/amphive-relay/backup.log`. This batch made it resolve the DB container
      instead of hardcoding a name that depends on which compose file the VM
      runs (it would otherwise have failed silently every night after a rebuild
      from the repo compose file) and made it stamp
      `backups/LAST_SUCCESS`, so staleness is one `ls -l` away — but a
      silently-failing cron is still a backup you do not have. Verified live
      2026-08-18: backups are current.

---

- [x] **`mosquitto message_size_limit` is repo-only, not on the prod broker.** **DONE (stale entry):** the live VM config has had `message_size_limit 8192` since 2026-08-11 and the broker container started 2026-10-20 with it (checked 2026-11-16). Original note follows.
      **(Low, quick.)** `backend/services/mqtt/router.py:16-23` comments that the
      broker's `message_size_limit 8192` (`deploy/config/mosquitto.conf:45`) is
      "the primary gate", but `deploy.ps1` never ships broker config, so the prod
      broker almost certainly still runs mosquitto's 256 MB default — the only
      real ceiling is the 16 KB app-layer guard. `SECURITY.md` claims the broker
      caps at 8 KB (true of the repo, not the running broker). **Fix:** `scp` the
      conf to the VM + recreate the `mqtt` container; reconcile the stale
      `deploy/k8s/mosquitto.yaml` copy.

- [x] **Firmware release "deactivate" is a one-way trap.** **DONE 2026-08-11:**
      added `POST /api/admin/firmware-releases/{id}/reactivate` + a Reactivate
      button in `AdminFirmwareReleases.jsx`, and re-uploading/re-registering a
      **deactivated** version now overwrites its url/notes and reactivates it
      (an ACTIVE version is still a hard 400). **(Med.)** There was a
      `.../deactivate` endpoint (`backend/routers/admin.py:1379`) but no
      reactivate, and the upload endpoint rejected any existing version even when
      it was deactivated — so a deactivated release could neither be re-enabled
      nor re-uploaded (stranded the 2.5.0 release; unblocked by a hand DB
      `is_active=true`).

- [x] **Startup-migration hazards (latent outage).** **DONE 2026-08-11:** the
      CI single-head guard shipped in PR #110
      (`backend/tests/test_migration_heads.py`, pure/no-DB), and the
      writing-a-migration conventions (out-of-band backfills,
      `CREATE INDEX CONCURRENTLY` via `autocommit_block` on hot tables,
      single-head, least-priv grant limits) are now documented in
      [DATA_MODEL.md](DATA_MODEL.md) §4. **(Low, preventive.)**
      `init_db` runs `alembic upgrade head` on every boot inside the single
      backend container (`backend/database/db.py:259-260`). A future slow
      migration (a big backfill `UPDATE`, or a non-`CONCURRENTLY` index on the
      large `telemetry_readings` table) would hold locks and stall startup =
      downtime, since `up -d` recreates the only backend container. Separately,
      the "PROVISIONAL NUMBERING" pattern + parallel agents can produce two
      migration heads, which wedges boot until hand-merged. **Fix:** convention
      to run data backfills out-of-band and use `CREATE INDEX CONCURRENTLY`
      (Alembic `autocommit_block`) on hot tables; add a CI single-head check.

- [x] **Document the least-privilege role's object-class limits (latent).**
      **DONE 2026-08-11:** noted in the [DATA_MODEL.md](DATA_MODEL.md) §4
      writing-a-migration conventions (cross-referencing
      `_provision_runtime_role`'s in-code OBJECT-CLASS LIMIT note).
      **(Low.)** The runtime grant is `... ON ALL TABLES` + `ALTER DEFAULT
      PRIVILEGES` in schema `public` (`backend/database/db.py:201-211`). This
      covers tables/views/sequences created by the owner in `public` — but NOT
      materialized views, objects in a new schema, or objects created by a
      different role. A future migration adding any of those would give
      `amphive_app` "permission denied" at runtime, invisible to CI. **Fix:**
      note "public-schema tables/views/sequences only" in the migration guide;
      grant explicitly for anything else.

- [x] **`.env.template` missing the firmware-upload keys.** (Moot 2026-12-23: the Google bucket variable is removed.) Stale, checked 2026-11-17: `deploy/config/.env.template` already documents both as LEGACY commented keys, and uploads now publish to GCS via `FIRMWARE_GCS_BUCKET`. Was: **(Low.)** Add
      `PUBLIC_API_ORIGIN` and `FIRMWARE_IMAGE_DIR` to
      `deploy/config/.env.template` (only referenced in a compose comment today),
      so a new deploy doesn't silently mis-configure the upload feature. Part of
      the broader deploy.ps1-doesn't-ship-`deploy/` drift (mosquitto.conf,
      compose, Caddyfile are all VM-managed — see the config-drift note in the
      2026-08-04 sweep).

- [ ] **On-hardware verification backlog (operator, no code).** **(Reality-
      check.)** fw 2.5.0-direct's WiFi-reconnect fix was OTA'd and hardware-verified
      on 2026-08-04 (the gateway reconnected unaided), and the gateway now
      runs 2.9.0-direct, so that check is closed. Still open: the standing
      "on-device verify pending" cluster that only rides to the field via manual
      OTA: crash-recovery duration watchdog (fw 2.1.0), offline-resync per-entry
      `session_id` billing attribution (fw 2.1.0), energy-integrator NVS restore
      (needs ≥50 Wh accrued), and the two-real-plug multi-plug concurrency path
      (needs a second unit). `docs/TESTING.md` notes firmware has zero
      host-runnable tests — these billing/safety paths are on-device-only.

- [ ] **(Note, not a bug) `_persist_telemetry` loads the `Plug` row without
      `with_for_update`** (`backend/services/mqtt/telemetry.py:395`), so
      concurrent frames for one plug can last-writer-wins on
      `current_power_w`/`last_telemetry_at`/`last_*_energy_kwh`. Session energy
      is under the session row lock (not affected); the unmetered-consumption
      baseline race is already documented in-code as an accepted best-effort
      safety net. Recorded so it isn't mistaken for an untracked bug.

---

## Immediate (this week) — security & correctness

- [x] **[2026-07-06 audit] Lock down the ESP32 provisioning portal.** Done
      fw 1.6.0 (2026-07-11) — a per-device setup code (random, NVS-persisted,
      printed over serial for the unit label) is the WPA2 passphrase of the
      setup AP **and** a constant-time-checked token on `/save` (wrong code →
      1 s throttle + 403); the portal runs AP-only and the device reboots
      after 10 min of portal inactivity (also self-heals the §8.4 Wi-Fi-loss
      fallback). (SEC §8.1, was **CRITICAL**)
- [x] **[2026-07-06 audit] Reject session starts on OFFLINE/MAINTENANCE plugs.**
      Done 2026-07-11 — any non-`AVAILABLE` status now 409s; new plugs (default
      OFFLINE) need a CPO enable before first use. (TD#22)
- [x] **[2026-07-06 audit] Guard telemetry ingestion.** Done 2026-07-11 —
      guarded casts + int plug_id + finiteness check, and
      `plug.gateway_id == <topic gateway>` verified before session totals AND
      the raw-sample enqueue. (TD#25, SEC §3/§8.5)

- [x] **Commit the `tools/` secret strip.** Done (`3e20dbd`, 2026-07-05) — all
      five helpers now read `TAPO_EMAIL` / `TAPO_PASSWORD` / `TAPO_PLUG_IP` from
      env and fail closed; no real secret remains in HEAD. (TD#1)
- [x] **Rotate every burned secret**: WireGuard keypair, DuckDNS token, Tapo &
      DB passwords — all rotated at the source 2026-07-06. Dead old values remain
      in git history (optional scrub). (TD#2, SEC §1)
- [x] **Take MQTT off the public internet**: broker bound to the overlay IP
      `100.87.241.70` and the GCP firewall restricted to tcp:80/8000 (1883
      dropped), 2026-07-06. Broker *auth* still pending. (TD#3, SEC §3)
- [x] **Lock CORS** to the known frontend origin(s): the wildcard is replaced by
      an explicit allowlist in `backend/main.py:187` (localhost, `amphive.duckdns.org`,
      VM IP; http+https). Committed and **deployed** 2026-07-06 (verified in prod:
      allowed origin echoed, evil origin gets no ACAO header). (TD#4)
- [x] **Fix the `stop_charging_session` ledger inconsistency** (2026-07-06):
      previously, when `final_cost > balance`, the `max(0, …)` clamp forgave debt
      but still wrote a ledger `amount = -final_cost` with `balance_after = 0`, so
      the ledger no longer reconciled (running balance couldn't be derived by
      summing `amount`). Now debits `actual_debit = min(final_cost, balance)`, and
      the ledger `amount`, `balance_after`, `session.coins_spent`, and the API
      response all use that same delta. Any forgiven shortfall is noted in the
      ledger description and logged as a warning. (`backend/main.py:797`)

## Next week — reliability & structure

- [x] **Fix the login/`/me` `MultipleResultsFound` crash** (2026-07-06):
      `check_and_speed_up_active_session` assumed at most one ACTIVE session per
      user and 500'd login/session-restore for users with more (observed in prod
      with 3). Now iterates all; regression tests in
      `backend/tests/test_active_session_speedup.py`. (IMPL §3.39)
- [x] **Reject session start when the gateway is offline** (2026-07-06):
      `/api/sessions/start` now 409s unless the gateway is *live* —
      `gateway_is_live` requires status ONLINE **and** `last_seen_at` within
      `GATEWAY_LIVENESS_WINDOW_SEC` (env, default 120 s). Telemetry now
      refreshes `last_seen_at` (throttled 1/min per gateway in `MQTTManager`),
      so long-connected gateways stay live without reconnecting; the model's
      misleading `onupdate=now` hook is removed. Tests:
      `backend/tests/test_gateway_liveness.py`. (IMPL §3.40)
- [x] **Add a backend session reaper** (2026-07-06): lifespan-owned
      `SessionReaperService` sweeps every `SESSION_REAPER_INTERVAL_SEC` (60 s)
      and finalizes ACTIVE sessions with no telemetry for
      `SESSION_STALE_TIMEOUT_SEC` (300 s; `COALESCE(last_telemetry_at,
      started_at)`). Reaping goes through the same `finalize_charging_session`
      path as a user stop — which now **locks the session row** and re-checks
      ACTIVE, also closing the pre-existing double-stop double-debit race.
      Tests: `backend/tests/test_session_reaper.py`. (IMPL §3.42)
- [x] **Decide one-active-session-per-user** (2026-07-07): **decided — allow
      up to 2 concurrent sessions per user** (`MAX_ACTIVE_SESSIONS_PER_USER`,
      env, default 2), enforced in `/api/sessions/start` under a user-row
      lock (concurrent starts serialize, so the cap can't be exceeded by a
      race). `/api/sessions/active` now returns **all** active sessions
      (top-level fields still mirror the newest for older clients), and the
      frontend lists every session (Home banners, Session-page switcher), so
      none is unreachable/un-stoppable anymore. Tests:
      `backend/tests/test_max_active_sessions.py`. (IMPL §3.45)
- [x] **Map duplicate-registration race to 400** (2026-07-06):
      `/api/auth/register` and `/api/cpo/setup` caught only the sequential
      duplicate via exists-check; the concurrent one escaped as a raw
      `IntegrityError` 500. Both now catch it at commit/flush and return the
      same 400 as the sequential path. Tests:
      `backend/tests/test_registration_races.py`. (IMPL §3.41)
- [x] **Republish OFF when a gateway reconnects with no ACTIVE session on its
      plug** (2026-07-07). Observed on-device: the ESP32 lost power mid-session,
      the reaper finalized the session, and on reboot the firmware's NVS crash
      recovery resumed it — relay back ON, telemetry `occupied`, nobody billing.
      `_persist_gateway_status` now re-sends OFF (best-effort, no-wait) to each
      of the gateway's plugs without an ACTIVE session whenever it reports
      `online`. Tests: `backend/tests/test_reconnect_off_republish.py`.
      (IMPL §3.43)
- [x] **Add CI** (2026-07-07): `.github/workflows/ci.yml` — `pytest
      backend/tests` (python 3.11, postgres:15 service provisioned for the
      planned Phase-1 integration tests) + `npm run lint`. Runs on push to
      main and on PRs; both jobs verified green locally before committing.
      (TD#13)
- [x] **Adopt Alembic** (2026-07-07): `backend/migrations/` with a frozen-DDL
      baseline (`0001_baseline`, compiled from the models — captures
      everything the retired `_INPLACE_UPGRADES` produced); startup
      (`db.py:init_db`) stamps pre-Alembic databases at the baseline then
      runs `upgrade head`; `schema.sql`/`schema_v2.sql` deleted. CI proves
      the baseline == models on the postgres service
      (`backend/tests/test_migrations.py`). Future schema changes ship as
      revisions: `alembic -c backend/alembic.ini revision --autogenerate`
      (needs a reachable DB — CI or the VM). (TD#5)
- [x] **Split `backend/main.py`** (2026-07-07): 2,384 → 221 lines. Routes
      moved verbatim to `backend/routers/{auth,groups,plugs,sessions,payments,
      direct,cpo}.py`; schemas to `backend/schemas.py`; runtime handles to
      `backend/state.py` (attribute access — survives the lifespan rebind);
      session helpers to `services/session_lifecycle.py`. OpenAPI parity
      verified: 36 operations before and after. (TD#7)
- [x] **Money → `Numeric(12,2)`** (2026-07-06) for `coin_balance`, `coins_spent`,
      ledger `amount`/`balance_after`. Columns migrated in place via a guarded
      `ALTER … TYPE NUMERIC(12,2)` in `db.py:_INPLACE_UPGRADES`; all wallet math now
      goes through `services/money.to_money` (Decimal, half-up 2 dp), eliminating
      float drift. Energy/power stay `Float` (measurements). The DB-level
      non-negative-balance CHECK landed 2026-07-07 as Alembic revision
      `0002_wallet_non_negative` — the first post-baseline revision (clamps
      legacy negatives to 0, then adds `ck_users_coin_balance_non_negative`).
      (TD#6, SEC §5)
- [x] **Unique `razorpay_payment_id`** is in place and enforced — `db.py`
      creates `uq_ledger_razorpay_payment_id`, and `_credit_topup` relies on the
      `IntegrityError` from a concurrent insert (not just the pre-lock SELECT) to
      stay idempotent across the /verify + webhook race. (SEC checklist)
- [x] **Persist the firmware energy integrator** to NVS (2026-07-06):
      `s_energy_wh` is restored on `tapo_init` and written throttled (per 50 Wh),
      so crash recovery keeps the energy watchdog armed. **Flashed on-device
      2026-07-06** (ESP-IDF v5.3.3 now installed at `C:\esp\v5.3.3`); the
      cross-reboot restore hasn't been explicitly exercised yet — needs ≥ 50 Wh
      accrued to hit the throttled write. (TD#19)

## Next month — scale & polish

- [x] **[2026-07-06 audit] CPO admin audit log.** Done 2026-07-12 — new
      `audit_logs` table (Alembic `0007_audit_log`) + `services/audit.py`
      (non-fatal write: a failure is logged, never breaks the admin action),
      wired into gateway create, plug create, plug status change, group
      create/delete, and access-code regen in `routers/cpo.py`; read via
      `GET /api/cpo/audit`. Gateway/plug delete have no endpoint yet to hook.
      (TD#26)
- [x] **[2026-07-06 audit] Fix crash-recovery duration watchdog.** Done —
      persisted-elapsed (not SNTP: no wall-clock dependency, and SNTP would
      over-count power-off time): `session_params_t.elapsed_s` is re-persisted
      on a 30 s throttle in the telemetry task, and recovery back-dates
      `start_time_s = now − elapsed_s` so the duration cap counts total
      elapsed across reboots (worst-case overrun ≈ one persist interval).
      Shipped in fw 2.1.0-direct; on-device verify pending. (TD#23)
- [x] **[2026-07-06 audit] Stamp `session_id` into the offline ring buffer.**
      Done — each `offline_log` entry stores a compact `uint32_t` session id
      (+ occupied state) at capture time; the resync payload echoes it (plus
      `relay`/`offline:true`) so the backend attributes each buffered reading
      to its exact session and drops frames for finalized ones. Shipped in
      fw 2.1.0-direct; on-device verify pending. (TD#24)
- [x] **[2026-07-06 audit] Structured logging + correlation ids — backend.**
      Done 2026-07-12 — `backend/logging_config.py` (JSON-lines formatter on
      the root logger, `correlation_id` ContextVar + `logging.Filter`, env
      `LOG_LEVEL`/`LOG_FORMAT`); a FastAPI middleware binds/echoes
      `X-Request-ID` per request so an HTTP request traces through to the
      MQTT command it triggers. Hot-path f-strings converted in
      `routers/auth.py`, `routers/sessions.py`,
      `services/session_lifecycle.py`, `services/mqtt_manager.py`. Broker log
      now also persists to a file on the `mosquitto_log` volume (durable
      across container recreation), stdout bounded via the compose
      `logging:` driver. Tests: `backend/tests/test_logging.py`. Still open:
      a firmware log topic for field diagnostics (serial-only today). (TD#28)
      UI shipped 2026-11-17 (feat/f4-diagnostics-ui): CPO gateway Logs
      drawer (CpoGateways), admin Logs tab (AdminGateways), CPO `/cpo/audit`
      page (CpoAudit.jsx, TD#26 trail now visible). Diagnostics UI done
      (built 2026-11-17 on release/2026-11-17-w1, deployed 2026-11-19).
- [x] **[2026-07-06 audit] Registration validation.** Done 2026-07-11 —
      `EmailStr` + 8-72 char password rule; login left unvalidated for
      pre-rule accounts. (TD#30)
- [x] **[2026-07-06 audit] Portal reachability test.** Done — the portal's
      `/save` now pre-checks the submitted Wi-Fi credentials by briefly
      associating in AP+STA mode (`portal_precheck_wifi`, ≤ 20 s, fail-open:
      only a definite association failure blocks the save). The plug-IP half
      is moot — plug IPs come from the backend's retained roster (fw ≥ 2.0.0),
      so the portal no longer collects them. Limitation: the single radio may
      briefly drop the installer's phone off the setup AP during the test.
      Shipped in fw 2.1.0-direct; on-device verify pending. The CSS half of
      TD#31 was closed in fw 1.6.0 (`box-sizing:border-box`; the reported
      `width:100%%` was a mis-diagnosis — the HTML *is* printf-formatted, so
      `%%` already rendered as `%`). (TD#31)
- [x] **Kill N+1 queries** (2026-07-07) in `get_available_plugs`,
      `cpo_list_plugs`, `cpo_analytics_sessions`, `get_my_groups` — each is a
      single JOINed statement now; driver endpoints verified byte-identical
      against prod before/after. (TD#9)
- [x] **Extract the access-code generator** (2026-07-07): the 3 duplicated
      inline loops in the CPO group routes are now one
      `generate_unique_access_code(db)` helper (`backend/routers/cpo.py`),
      with tests in `backend/tests/test_access_codes.py`. (TD#10)
- [x] **Unify live telemetry** (2026-07-07): the legacy SSE endpoint
      (`/api/sessions/live/{id}`) and the `sse-starlette` dep are retired —
      the frontend has been Socket.io-only since 2026-07-04 and had zero
      references to it. (TD#12)
- [x] **Set `TELEMETRY_RETENTION_DAYS` in prod** (2026-07-07): 90 days, wired
      through `.env` → compose → `telemetry_persistence` (prune runs ~hourly
      in the flush loop).
- [x] **cJSON on the firmware command path** (2026-07-06) instead of
      `strstr`/`sscanf`; MQTT buffers raised (topic 256, data 512) with an
      oversized/fragmented guard so a `session_id` can't truncate. **Flashed +
      verified on-device 2026-07-06** — ON commands carrying `session_id` parsed
      correctly through E2E sessions #77–79. (TD#11)
- [x] **Model plug geolocation** (2026-07-06): `Plug` now has nullable
      `latitude`/`longitude`; the driver/plug APIs return effective coords (the
      plug's own, else its gateway's site), and CPOs can set them via
      create/update. `MapComponent` plots only plugs with real coords and no
      longer uses `Math.random()` (which also moved markers on every re-render).
      (TD#17)
- [x] **Decide TypeScript** (2026-07-07): **decided — removed the toolchain**
      (`typescript`, `typescript-eslint`, `@types/*`, `tsconfig*.json`;
      `vite.config.ts` → `.js`). All app code stays plain JSX. Found in the
      process: the ESLint config only matched `**/*.{ts,tsx}`, so **lint had
      been passing while checking zero files** — it now lints `js/jsx`, and
      the 32 findings it surfaced were fixed (unused React imports under the
      automatic JSX runtime, use-before-define fetch functions, a dead
      `RAZORPAY_KEY_ID` const; `react-hooks/set-state-in-effect` disabled as
      policy with a comment). (TD#14)
- [x] **Fix `CpoSetup` redirect-during-render** (2026-07-06): the render-body
      `navigate()` is replaced with a declarative `<Navigate to=… replace />`. (TD#18)
- [x] **Add frontend tests** (2026-07-07): Vitest + RTL, 20 tests across 4
      suites — `AuthContext` (restore/login/logout/failed-restore cleanup),
      `ProtectedRoute`/`CpoProtectedRoute` (extracted from `App.jsx` into
      `components/ProtectedRoutes.jsx` for testability), the `TopUp` payment
      handler (asserts `/verify` sends **only** the Razorpay ids/signature —
      no client amount), and the multi-session `SessionContext`
      (restore/switch/start/stop). `npm test` wired into CI. (TESTING Phase 4)

## Launch readiness (opened 2026-07-11)

- [x] **Web HTTPS — Caddy TLS front door** (2026-07-11, **deployed + verified
      in prod**): `deploy.ps1` ships `docker-compose.tls.yml` by default
      (Caddy on 80/443, auto Let's Encrypt for `CADDY_DOMAIN`, Caddyfile
      generated from `.env`; `-NoTls` = plain-HTTP rollback); bare-IP requests
      are served, not redirected, so a DNS outage can't kill the site.
      Verified live: `https://amphive.duckdns.org` 200 with a validated LE
      cert (expires 2026-10-09, auto-renew), http→https 308, `/api` +
      Socket.io over https, CPO login; broker + gateways unaffected. The
      rollout rode out a real **DuckDNS nameserver outage** (~1 h; Caddy
      auto-retried the cert in — `deploy/docs/web_tls_rollout.md`). (SEC §3)
- [x] **Web HTTPS follow-ups** (closed 2026-12-23: the domain cutover was done 2026-07-20 and the firewall rules named here went with the Google project): ~~drop tcp:8000 from
      `allow-amphive-ports`~~ (tcp:80-only now; :8000 stays VM-local) and
      ~~add HSTS~~ (max-age=31536000 in the generated Caddyfile) — both
      **deployed + verified in prod**. **Real domain acquired 2026-07-20:
      `amphive.app`** (name.com; .app is HSTS-preloaded → https-only) —
      CORS/Socket.io allowlists + Caddy multi-domain serving (`amphive.app,
      amphive.duckdns.org` transition) shipped; cert issues automatically
      once the name.com A records point `@` and `cpo` at 8.231.81.12
      (parking IP still resolving at ship time). **Cutover verified live +
      duckdns names retired 2026-07-20** (allowlists + Caddy site blocks
      dropped). DECISION: bare-IP serve-mode stays (not flipped to a
      redirect) — it is the DNS-outage escape hatch and the frontend's
      unsplit bare-IP mode depends on it; a redirect would defeat both.
      (SEC §3/§6)
- [x] **Database + config backups** (history: that bucket and the disk snapshots were deleted in the 2026-11-29 move; see "2026-12-23 Oracle follow-ups") (2026-07-11, **live + verified
      end-to-end**): nightly `backup_db.sh` cron (21:00 UTC) does
      `pg_dump -Fc` + ops-config tarball (broker passwd/ACL hashes exist only
      on the VM) → `gs://amphive-db-backups` (private, 30-day lifecycle),
      last 3 sets kept locally; daily **disk snapshots** (14-day retention)
      attached to the VM disk. VM uploads keylessly (`devstorage.read_write`
      scope, ~48 s approved downtime); bucket IAM is create+view only —
      deletes from the VM are **denied**. Upload set verified in the bucket;
      **restore tested** into a scratch DB (row counts matched). Remaining
      ritual: quarterly restore drill (`deploy/docs/db_backup_restore.md`).

## Account & auth features (backlog)

- [x] **Password reset ("forgot password") flow.** Done 2026-07-20 —
      `POST /api/auth/forgot-password` issues a single-use, time-boxed token
      (SHA-256 digest in the new `password_reset_tokens` table, migration
      `0023`; `RESET_TOKEN_TTL_MIN`, default 30 min; always the same generic
      200 — no enumeration) and `POST /api/auth/reset-password` consumes it:
      same 8-72 password rule as registration, bcrypt rehash, `token_version`
      bump (revokes all sessions), token stamped used. Both rate-limited via
      `services/rate_limit.py` (`FORGOT_PASSWORD_RATE_LIMIT` 5/3600,
      `RESET_PASSWORD_RATE_LIMIT` 10/3600). Email via the new pluggable
      `services/email.py`: STARTTLS `smtplib` when `SMTP_HOST` / `SMTP_PORT` /
      `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` are set, otherwise the
      `FRONTEND_ORIGIN/reset-password?token=...` link is logged at WARNING
      (console fallback — the flow works without a provider; plug in real
      SMTP creds when one is chosen). Frontend: "Forgot password?" link on
      `Login` + `/forgot-password` and `/reset-password` pages. Tests:
      `backend/tests/test_password_reset.py` + the two page suites. (No
      security §; new capability.)
- [x] **Google login ("Sign in with Google" / OAuth2).** **SHIPPED 2026-08-02**
      (backend-driven authorization-code flow in `routers/auth.py`
      `google_login`/`google_callback` + a fragment-`code` exchange endpoint —
      no JS SDK): the callback verifies the id_token, upserts by **verified
      email** (linking `users.google_sub`, a nullable column with a partial
      unique index, to an existing email/password account when one exists), and
      issues the same app JWT the password flow does. **Live-gated:** hidden
      everywhere (`GET /api/config` `google_login_enabled: false`,
      `/api/auth/google/login` 503s) unless `GOOGLE_CLIENT_ID` /
      `GOOGLE_CLIENT_SECRET` / `GOOGLE_OAUTH_REDIRECT_URI` are set. **LIVE IN
      PROD (verified 2026-08-11):** the real Google Cloud OAuth client is
      configured — all three `GOOGLE_*` are set on the VM, `/api/config`
      reports `google_login_enabled: true`, and `/api/auth/google/login` 302s
      to `accounts.google.com` with the real client id + registered
      `redirect_uri=https://amphive.app/api/auth/google/callback`. Only residual
      is a full interactive click-through smoke (needs a real Google account;
      the front leg is confirmed). NOTE: because Google login is live, the
      OAuth account-pre-hijacking hole was a LIVE takeover — closed 2026-08-11
      (PR #118: link evicts the old password + bumps `token_version`), and the
      complete fix (email verification at registration) shipped 2026-08-11 too.
      (Original ask below.)
      Social login to cut
      onboarding friction. Add a Google OAuth2 authorization-code flow:
      `GET /api/auth/google/login` → Google consent → `GET /api/auth/google/callback`
      verifies the returned id_token, upserts a user by **verified email**
      (linking to an existing email/password account when one exists), and issues
      the same app JWT the password flow does. Persist the provider + subject
      (nullable columns or a `user_identities` table) so OAuth users need no
      password. **Needs a Google Cloud OAuth client** (client id/secret in `.env`,
      registered redirect URIs) and ideally a **real domain** for the redirect
      (DuckDNS is a demonstrated SPOF — see the web-HTTPS follow-up). Frontend: a
      "Continue with Google" button on `Login`. Consider generalizing to a
      provider table so more IdPs (Apple, etc.) can be added later.

## Wallet & payments features (backlog)

- [x] **CPO offline coin top-up, funded by the CPO's own earnings.** Done
      2026-07-21 — lets a CPO manually credit a driver's coin wallet for a
      cash payment collected offline, without creating coins out of thin
      air: `POST /api/cpo/topups` `{driver_email, amount_coins, note?}`
      computes the tenant's currently-available top-up pool (unsettled net
      session earnings since the settlement watermark, minus offline
      top-ups already issued in that same window —
      `services/payouts.py tenant_earnings_summary`'s `available_pool_coins`,
      the exact math `GET /api/cpo/earnings` displays as `topup_pool`),
      409s with the actual available figure if the amount would exceed it,
      row-locks the tenant then the driver, credits via `credit_wallet()`,
      and writes a driver-side `LedgerTransaction` (new `tx_type` enum value
      `cpo_topup`, added by `ALTER TYPE` in migration `0026` — the first
      migration in this repo to extend a native Postgres enum) plus a new
      `offline_topups` audit-ledger row and a driver notification.
      `GET /api/cpo/topups` lists the tenant's history (paginated
      `{total,items}`). The existing `POST /api/cpo/payouts` bank-payout
      request now pays out that same reduced figure (net minus top-ups
      already issued since the watermark) instead of the raw unsettled net,
      so a CPO can never draw the same earnings out twice — once as cash,
      once by bank/UPI; 400s cleanly when top-ups have already consumed the
      whole window. Console: `/cpo/earnings` gets an "Offline top-ups" card
      (available-pool figure + explainer, a Modal-then-ConfirmDialog
      "Credit a driver" flow stating the money math plainly, and a history
      table); the driver wallet ledger renders the credit as "Top-up by
      operator (cash)" (`utils/statusCopy.js` `txTypeLabel`). Tests:
      `backend/tests/test_offline_topups.py` (pool math, the
      payout-watermark interaction incl. a real-concurrency race test,
      409/404 paths, ledger reconciliation, tenant scoping, role gating).

## Long term — productionization

- [x] **[2026-07-06 audit] Multi-plug ESP32 gateway support** (shipped fw
      **1.7.1-direct**, **verified on-device 2026-07-12** — single-plug charging
      regression on the real gateway; two-real-plug test still needs a second
      unit). The firmware no longer drives a single plug: `main.c` keeps a `plugs_mutex`-guarded
      per-plug slot table (each slot = DB `plug_id` + LAN IP + a per-plug
      `tapo_plug_t` KLAP context + its own session/watchdog state), and
      `tapo_protocol.c` moved the KLAP session + energy integrator into that
      per-plug context (own mutex + NVS meter `wh_<plug_id>`). `session_nvs`
      persists **all** per-plug sessions in one atomic blob (each with `plug_id`
      + `local_ip`) so crash recovery restores every plug. The backend ships the
      target `local_ip` on ON/OFF (`send_plug_command(..., local_ip=…)`), which
      is how the gateway drives the right plug and learns unseen ones — no
      on-device roster, so the per-gateway broker ACLs and the backend
      `plug.gateway_id` check are untouched (SEC §8.5). The one physical gateway
      has a single plug, so a two-real-plug on-device test needs a second unit.
      (TD#20, SEC §8.5)
- [ ] **[2026-07-06 audit] Device security hardening** — flash encryption +
      Secure Boot v2 (NVS secrets are plaintext-extractable) and button-hold
      provisioning instead of the boot-time portal fallback (now LOW: the
      portal is WPA2-locked + code-gated + idle-times-out since fw 1.6.0).
      The overlay-key/anonymous-broker half of the original item was resolved
      2026-07-10 (direct MQTT: per-gateway creds + ACLs + TLS).
      (SEC §8.2/§8.4)
- [x] **[2026-07-06 audit] Driver notifications.** Done 2026-07-11 — per-user
      `notifications` feed (`services/notifications.py` + Alembic `0007`)
      written at every stop path (user/auto-stop/reaper/**safety cutoff** —
      cutoff alarms now also *finalize* the session instead of leaving it to
      the reaper), low-balance warning (once per session at
      `LOW_BALANCE_WARN_FRACTION`, default 80%), charger-offline (LWT with an
      ACTIVE session), and top-up credit. Delivered in-app (navbar bell +
      Socket.io user rooms) **and via Web Push** (VAPID, `pywebpush`;
      `frontend/public/sw.js`; keys in `.env`, push off gracefully when
      unset). Email deferred (no SMTP provider). Endpoints under
      `/api/notifications*` — see API_REFERENCE.md.
- [x] **[2026-07-06 audit] Auth rate limiting.** Done 2026-07-11 — per-IP
      in-process sliding window on `/api/auth/login` + `/register`
      (429 + Retry-After; `LOGIN_RATE_LIMIT`/`REGISTER_RATE_LIMIT` env,
      defaults 10/60s and 10/3600s), `services/rate_limit.py` + tests.
      Closes SEC §8.6 (JWT revocation half shipped 2026-07-08). (SEC §8.6)
- [x] **MQTT broker auth** — **enforced 2026-07-07** (SEC §3):
      `allow_anonymous false` + passwd file generated by `deploy.ps1` from
      `.env` (backend + gateway-fleet accounts), authenticated compose
      healthcheck, backend env plumbed, firmware credentials in NVS
      (`mqtt_user`/`mqtt_pwd`, optional portal fields) seeded + flashed on the
      dev gateway. Verified in prod: anonymous → `not authorised`; backend +
      ESP32 authenticate and telemetry flows. (SEC §3)
- [x] **MQTT broker TLS** — COMPLETE 2026-07-20: plaintext 1883 is no longer
      host-published (compose change; backend + fake-plug use the internal
      Docker network), so the only externally reachable listener is TLS 8883.
      Original staged rollout below. (SEC §3)
      (2026-07-08, code complete, staged rollout): a TLS
      listener on **8883** with a self-signed CA + server cert
      (`deploy/config/gen_mqtt_certs.sh`, SAN `IP:100.87.241.70`); firmware
      `1.2.0` embeds the CA and dials `mqtts://…:8883` (validates chain + IP
      SAN; no clock needed since `MBEDTLS_HAVE_TIME_DATE` is off). The
      plaintext `1883` listener stays up during transition (backend internal +
      OTA-rollback target), bound internal-only once all gateways are on 8883.
      Deploy ships certs via `deploy.ps1`; firmware ships via OTA. (SEC §3)
- [x] **MQTT broker DNS un-pinning — operator rollout** — **Done: verified
      2026-08-02** (`mqtt.amphive.app` A record resolves to the relay VM
      136.117.94.209; fw ≥2.3.0 fleet connects via the hostname over TLS —
      post-consolidation the broker, cert, and DNS all live on/point at
      `amphive-relay`). Original steps (code done, fw 2.3.0-direct): firmware default is now `mqtts://mqtt.amphive.app:8883`
      (was pinned `8.231.81.12`; NVS `broker_url` override + legacy-IP
      self-migration). Remaining operator steps, in order: reissue the server
      cert (same CA, dual DNS+IP SANs) → create the `mqtt.amphive.app` A
      record → deploy broker → OTA fleet. Runbook:
      `deploy/docs/mqtt_dns_rollout.md`.
- [x] **Finish Path A end-to-end**: real billed session on physical hardware over
      ESP32+MQTT, feeding the session/telemetry pipeline. **Achieved 2026-07-06** —
      a real ESP32 + P110 ran a billed session; the plug delivered correct energy
      and telemetry flowed through to the wallet debit. The run surfaced (and we
      fixed) a **session overbilling bug**: firmware published its lifetime energy
      meter instead of session-relative energy. **Closed later the same day:** the
      ESP32 was reflashed (ESP-IDF v5.3.3 toolchain installed) and consecutive
      billed sessions #77–79 verified each session's `kwh` starts at 0 and bills
      only its own energy; raw broker payloads confirmed the session-relative
      `kwh` + `session_id` echo. Note: the reflash also required refreshing the
      NVS `tapo_pwd` (the Tapo password rotation had stranded the gateway's
      provisioned copy → KLAP `handshake1 auth mismatch`). (IMPL §2, §3.35)
- [x] **OTA firmware updates** (2026-07-07): dual-OTA partition table
      (`partitions_ota.csv`) + `esp_https_ota` with bootloader rollback
      (`firmware/main/ota_update.c`), triggered by an `OTA` MQTT command /
      `POST /api/cpo/gateways/{id}/ota` (`send_gateway_ota`). Refuses
      mid-session; the new image cancels rollback only once it re-reaches the
      broker; `online` status now carries the `fw` version.
      **Verified end-to-end on-device 2026-07-08**: `1.1.0 → 1.1.1` pushed
      over MQTT (image served on the LAN) downloaded into `ota_1`, rebooted,
      booted `fw 1.1.1`, reconnected, and cancelled rollback
      (`marking image valid`). (IMPL 15)
- [x] **Reconcile or retire K8s manifests** (2026-07-07): **retired** —
      `deploy/k8s/README.md` banner-marks them unmaintained reference
      material (divergence documented); `docs/DEPLOYMENT.md` no longer
      presents them as a parallel deployment model. (TD#15)
- [ ] **TimescaleDB** (hypertables/retention/continuous-aggregates) for
      `telemetry_readings` if telemetry volume grows. (IMPL 2)
- [x] **Signed OTA + public HTTPS image host** (2026-07-10, **rolled out**):
      fw ≥ 1.4.0 verifies an ECDSA app signature on every update
      (`SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT`; key
      `firmware/secure_boot_signing_key.pem`, gitignored — **back it up**)
      and refuses plain-http downloads (`ALLOW_HTTP` removed; backend
      `CpoGatewayOtaRequest` now `^https://`, **deployed**). Images live on the
      public-read bucket `gs://amphive-fw`. The real gateway `1cc3abb4fb54`
      was OTA'd end-to-end over direct-MQTT from `1.3.2-direct` → signed
      **`1.5.0-direct`** (`OTA_OK_REBOOTING` → offline → back online on 1.5.0,
      rollback cancelled). From 1.4.0 onward only signed images install.
      Runbook: `deploy/docs/ota_image_publishing.md`. (SEC §3)

## Shipped 2026-07-10 — safety, alarms & live UX

- [x] **Firmware unauthorized physical-on guard (fw 1.5.0).** The relay ON with
      no active session (physical button / Tapo app / stale NVS resume) is forced
      OFF locally every poll and alarmed once per episode (`UNAUTHORIZED_ON`,
      rising-edge) using the plug's real `device_on`. Live on the real gateway;
      backend ingestion verified in prod. Remote physical-press trigger is
      unit-tested + by-construction (no LAN path to press it remotely).
- [x] **Trapezoidal energy integration (fw 1.5.0).** Driver-side kWh integrator
      switched from left-rectangle to the trapezoidal rule (average of
      consecutive power samples) for lower error on ramping loads at 10 s cadence.
- [x] **Backend alarm ingestion + CPO events feed.** Subscribes
      `amphive/gateways/+/alarms`; persists `gateway_events`
      (Alembic `0005_gateway_events`); broadcasts `gateway_alarm` Socket.io;
      `GET /api/cpo/events` + `POST /api/cpo/events/{id}/ack`. Tests in
      `test_mqtt_manager.py`; verified live in prod.
- [x] **Driver gateway-offline UX.** `/api/plugs/available` + `/api/plugs/{id}`
      now return `gateway_online`; Home dims/disables unreachable chargers.
- [x] **Live-monitor robustness.** Socket.io `telemetry` now carries
      `relay_on`/`voltage_v`/`is_stale`/`age_sec`; the session monitor shows a
      client-side ticking clock, a "reconnecting" staleness banner, a voltage +
      relay line, and per-plug alarm banners. Tests in `SessionMonitor.test.jsx`.
- [x] **Gateway firmware-version tracking.** `gateways.firmware_version`
      (Alembic `0006`) populated from the `online` status `fw`; exposed in
      `GET /api/cpo/gateways` and shown in the CPO plugs table. Verified live
      (real gateway → `1.5.0-direct`).
- [x] **CPO Gateways page + OTA-from-UI.** New `/cpo/gateways` fleet view
      (status, fw, last-seen, plug count) with a one-click OTA modal
      (`POST /api/cpo/gateways/{id}/ota`), so operators push updates without curl.
- [x] **Unified wallet ledger.** `GET /api/wallet/ledger` returns top-up
      credits **and** session debits with running balance; the driver History
      page is now tabbed (Charging Sessions / Wallet Ledger). Closes the
      old debits-only gap.
- [x] **Pricing clarity.** Public `GET /api/config` (tariff, min-balance,
      coin↔INR); Home shows the rate + balance-covers-≈-kWh with a top-up nudge;
      session monitor reads the rate from config. `MIN_START_BALANCE_COINS` env.
- [x] **Prepaid protection: auto-stop on balance exhaustion.** Backend
      finalizes a session once accrued cost reaches the wallet balance (env
      `AUTO_STOP_ON_BALANCE_EXHAUSTED`), so a drained wallet can't keep charging
      for free. Driver-facing low-balance warning in the monitor pairs with it.
      Tests in `test_mqtt_manager.py` + `SessionMonitor.test.jsx`.
- [x] **Post-session receipt.** The stop path returns a full billing summary
      (energy, peak power, duration, coins charged/shortfall, balance before→
      after, plug, timestamps); the Session page shows a `SessionReceipt` card
      on stop. **Verified live end-to-end** (real billed session on the fake
      plug: 0.101 kWh → 0.51 coins, wallet debited + ledger reconciled).
- [x] **CPO session CSV export** and **operator-side amps** in the load
      analytics (`avg_current_a`/`max_current_a`; dashboard shows peak W + A).
- [x] **Token revocation / shorter-lived JWTs** (2026-07-08): every JWT
      carries the user's `token_version` epoch (`tv` claim), re-checked per
      request; `POST /api/auth/logout` bumps it to revoke all of a user's
      tokens ("log out everywhere", no blacklist table). `JWT_EXPIRY_DAYS` is
      now env-configurable (default 7). Migration `0003_token_version`;
      frontend `logout()` calls the endpoint; tests in
      `backend/tests/test_token_revocation.py` +
      `frontend/src/contexts/AuthContext.test.jsx`.
- [x] **Replace `frontend/README.md`** (2026-07-07): real package docs (stack,
      commands, env vars, layout, conventions) pointing at `docs/` as the
      canonical source. (TD#16)

---

### Done recently (context, so these don't read as open)
RBAC enforced · unauthenticated provisioning removed · wallet updates row-locked
· webhook auto-credit idempotent · SSE authenticated · server-authoritative
payment amount · JWT known-default refusal · Socket.io `get_participants`
regression fixed · firmware KLAP v2 driver · NVS session persistence + offline
buffering · over-current/thermal cutoffs. See
[IMPLEMENTATION_STATUS.md §3](IMPLEMENTATION_STATUS.md) for the full list.
