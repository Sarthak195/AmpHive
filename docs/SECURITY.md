# AmpHive — Security Notes

*Verified against source on 2026-07-20; hosting entries updated 2026-12-23 for
the Oracle Cloud server ([§6](#6-operational-notes)). This is a developer-facing
inventory of known security gaps, not a formal audit. Items are roughly ordered
by severity.*

> Several real secrets were committed to git history. **As of 2026-07-06 all four
> — WireGuard keypair, DuckDNS token, Tapo password, DB password — have been
> rotated at the source**, so the history copies are now dead. Removing them from
> `HEAD` was never remediation on its own; rotation was. A history scrub remains
> optional hygiene.

> **Recently fixed** (see [§7](#7-recently-fixed)): RBAC is now enforced on all
> `/api/cpo/*` routes, the unauthenticated `gateways/register` / `plugs/register`
> endpoints were removed, wallet updates are row-locked, and the Razorpay webhook
> credits idempotently. The items in §1–§6 are the gaps that **remain**.

> **2026-07-06 follow-up audit:** [§8](#8-firmware--gateway-device-security--backend-follow-up-gaps-2026-07-06-audit)
> adds the **firmware/gateway device attack surface** plus a few backend
> authn/integrity gaps. Statuses re-checked 2026-07-11: the overlay-key +
> anonymous-broker item (§8.3) and JWT revocation (§8.6) were resolved by the
> 2026-07-08…10 work, and the open provisioning portal (§8.1, was CRITICAL)
> was locked down in fw 1.6.0 (WPA2 setup AP + setup code on `/save` + idle
> timeout). The still-open device items (no flash-encryption §8.2, boot-time
> portal fallback §8.4) are the highest-severity *open* gaps — read §8 first.

> **2026-08-02 whole-surface audit + hardening batch — RESOLVED.** A five-track
> parallel audit (authz/tenancy, injection/SSRF, money-path, infra/MQTT,
> frontend) plus a fix batch closed the following. **The one genuinely
> exploitable cross-tenant vuln** was the MQTT alarms handler: `services/mqtt/
> alarms.py::_persist_gateway_event` resolved the tenant from the (ACL-enforced)
> gateway topic but never checked that the payload's `plug_id` belonged to that
> gateway, so an operator with valid creds for their *own* gateway could publish
> `{"error":"THERMAL_CUTOFF","plug_id":<victim>}` and force-finalize/maintenance
> another tenant's plug (cross-tenant DoS + forced billing). Fixed by mirroring
> the ownership check `telemetry.py` already does (drop/null a foreign `plug_id`
> before any finalize/maintenance/notify). Also fixed: **Socket.io revocation
> lag** (connections re-validate `token_version`/`is_disabled` on every
> authenticated event now, force-disconnecting a revoked/disabled account —
> previously only checked at connect); **dispute-refund clawback race**
> (`cpo_resolve_dispute` now takes the same `Tenant` `FOR UPDATE` lock that
> payout/top-up take, so a self-dealing CPO can't race its own dispute-approve
> against its own payout to skip the refund deduction); **CSV/formula injection**
> in the two `.csv` exports (`services/csv_safe.py` neutralizes leading
> `= + - @`/tab/CR); a **blanket per-IP `/api` rate-limit floor** (`API_RATE_LIMIT`,
> §8.6) plus dedicated limiters on **group-code join** (`GROUP_JOIN_ACCOUNT_RATE_LIMIT`)
> and **CPO setup** (`CPO_SETUP_ACCOUNT_RATE_LIMIT`); an explicit **request-body
> size cap** (`MAX_REQUEST_BODY_BYTES`, default 1 MB, 413; since 2026-08-04 one
path-exact carve-out, `FIRMWARE_UPLOAD_MAX_BYTES` 4 MiB, for the admin
firmware-image upload — mirrored by an 8m nginx `location`) + nginx
> `client_max_body_size`; **bounded** the previously-uncapped `/api/plugs/available`,
> `/api/plugs/public`, `/api/groups/my` list endpoints; `RegisterRequest.full_name`
> `max_length` (422 not 500); a loud CRITICAL guard on the weak `DATABASE_URL`
> dev-default; and frontend **OAuth token history-scrub** + `noopener` on invoice
> `window.open`. Confirmed clean in the same audit: no SQLi, no backend SSRF (the
> OTA `firmware_url` is relayed to the device over MQTT, never fetched by the
> backend, and is admin-only + ECDSA-signature-gated), no path traversal, no XSS,
> no IDOR across all routes, CSRF-resistant bearer auth.

> **2026-08-04 threat audit + remediation batch.** A four-track audit
> (DB/injection, authz/tenancy, secrets/config, injection/SSRF/MQTT) found the
> authz/tenancy and secrets surfaces clean (the new admin console + firmware
> upload/serve endpoints all correctly gated; path-traversal + SSRF defenses
> hold) and no live SQL injection anywhere. The one HIGH finding and the rest
> were fixed in this batch:
> - **DB privilege separation (HIGH).** Request-serving previously ran on the
>   `DATABASE_URL` role, which in prod is the Postgres **superuser** (full DDL +
>   `COPY..TO PROGRAM`), so any *future* SQLi would escalate to `DROP TABLE` /
>   DB-host RCE. Requests now serve through a separate **non-superuser role**
>   (`amphive_app`, DML-only — cannot DROP/ALTER a table); the owner role keeps
>   DDL for migrations alone. Safe-inert by default (unset `APP_DB_PASSWORD` =
>   prior behavior); activated per-env by setting `APP_DB_PASSWORD`, on which the
>   app idempotently provisions the role after migrations and verifies the runtime
>   connection before serving (`backend/database/db.py`). See §2.
> - **MQTT payload DoS (MEDIUM).** The router drops any inbound frame over
>   `MAX_MQTT_PAYLOAD_BYTES` (16 KB) before decoding, and catches
>   `RecursionError`/`ValueError`/`MemoryError` (not just `JSONDecodeError`) — so
>   an authenticated-but-hostile gateway can neither memory-DoS the shared
>   backend nor crash the paho callback thread. The repo's `mosquitto.conf` also
>   sets `message_size_limit 8192` as a broker-side primary gate, **but that file
>   is VM-operator-managed and NOT shipped by `deploy.ps1`** — so on any broker
>   not yet manually updated, the *deployed* backstop is the 16 KB app-layer
>   guard alone (push the conf + recreate the `mqtt` container to activate the
>   broker cap; tracked in docs/TODO.md "2026-08-04" backlog).
>   **Update 2026-11-16:** the live VM broker has run with `message_size_limit
>   8192` since 2026-08-11 (container started 2026-10-20 with it, checked
>   2026-11-16), so the 8 KB broker cap is now real on prod.
> - **Web-Push SSRF (LOW).** Subscription `endpoint` URLs are validated
>   (`is_safe_push_endpoint`) at both the subscribe API (422) and the send path
>   (skip+log) — `https` public FQDN only, IP-literal/loopback/link-local/private/
>   internal hosts rejected — closing the authenticated blind-SSRF via the
>   notification fan-out.
> - **Hardening.** Backend `:8000` and dev `db`/`mqtt` ports loopback-bound in the
>   compose files (no longer relying solely on the cloud firewall); `deploy.ps1`
>   now re-validates `POSTGRES_PASSWORD` on **every** deploy (not just first
>   bootstrap); payments credit path fails closed when an order lacks its
>   `user_id` note; CPO top-up email lookup made case-insensitive; MQTT discovery
>   `unique_id` truncated; `bcrypt` requirement/lock pin reconciled.

> **2026-08-18 production-readiness audit + remediation batch.** A whole-product
> pass (secrets, DB, authn/z, input validation, uploads, rate limiting, API
> surface, headers/CORS/CSRF, transport, sessions, privacy/legal, deletion and
> retention, storage, error handling, dependencies, payments, email/webhooks,
> frontend, SEO, accessibility, mobile, performance, error pages, production
> config, backups, data export, access control). The security surface was
> already in good shape — **no SQL injection, no IDOR across all 127 routes, no
> path traversal, no SSRF, no XSS, no mass assignment, and the payment path
> (server-authoritative amounts, webhook HMAC fail-closed, dual-layer
> idempotency) all re-confirmed clean**. What this batch closed:
>
> - **Unbounded input reaching the database (five classes of unhandled 500).**
>   15 free-text fields had no `max_length` while mapping to bounded columns, so
>   an oversize value arrived as asyncpg `StringDataRightTruncation`; the `days`
>   lookback on the five CPO analytics routes + the invoice CSV was unclamped,
>   so `days=10**9` raised `OverflowError` **inside** the handler — a one-request
>   500 any authenticated CPO could fire. Both now bounded (`schemas.py`,
>   `routers/cpo/_common.py clamp_days`). Five list endpoints that returned
>   their whole result set now take a clamped `limit`/`offset`.
> - **`Plug.local_ip` was unvalidated free text** that the backend republishes
>   verbatim into the retained MQTT roster, where the gateway firmware consumes
>   it as a **network target**. Now an IP literal or a plain hostname — no
>   scheme, port, path, whitespace or quotes (`schemas.validate_local_ip`).
> - **Bare-admin writes on tenant-scoped CPO routes.** `require_role("cpo",
>   "admin")` also admits a platform admin, whose `tenant_id` is NULL by design.
>   `cpo_create_group` / `cpo_create_tariff` wrote that NULL into a NOT NULL
>   column (IntegrityError -> 500), and — worse — `cpo_claim_gateway` stamped
>   `claimed_at` while leaving the owner NULL, **permanently burning the claim
>   code**. All four paths now take the existing `_require_tenant_id` 400.
> - **Reset / verification tokens were written to stdout.** With `SMTP_HOST`
>   unset the console fallback logged the whole message body — which for those
>   two mails is a live single-use **account-takeover credential** — into
>   `docker logs`, journald and any downstream log shipper. Body redacted by
>   default; `EMAIL_CONSOLE_FALLBACK=full` restores it for local development.
> - **PII in logs.** Every auth event and CPO mutation logged the actor's email
>   address. `user_id` is already logged and is the real correlator, so
>   addresses are now masked (`s***k@example.com`) by ONE handler-level
>   `logging.Filter` (`logging_config.PiiRedactionFilter`) rather than at ~45
>   call sites — future call sites are covered without anyone remembering.
>   Exception text in those records is masked too. Uvicorn's own loggers do
>   not pass through this handler, so they are not covered.
>   `LOG_REDACT_PII=0` is an incident-response escape hatch.
> - **Unmetered surfaces.** The `/socket.io/` namespace had **no rate limit at
>   all** (the blanket middleware only engages under `/api/`) while each connect
>   spends a JWT decode + a `users` SELECT before rejecting a bad token — now
>   capped per IP, sharing the HTTP limiters' trusted-proxy-hop derivation via
>   the extracted `client_ip_from_forwarded`. `/docs`, `/redoc` and
>   `/openapi.json` published a map of all 127 routes, sat outside the blanket
>   limiter's path prefix, and are now off unless `ENABLE_API_DOCS` is set.
> - **Headers are no longer proxy-only.** The app itself now sets `nosniff`,
>   `DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store`
>   and an API-appropriate `default-src 'none'` CSP with setdefault semantics
>   (the proxy's richer app CSP still wins), so a response reaching uvicorn
>   directly is no longer bare. HTML responses (the printable GST invoice) get
>   their own document CSP instead of the JSON one. At the edge: CSP gained
>   `frame-ancestors 'none'` + `object-src 'none'`, `Permissions-Policy` added,
>   `server_tokens off`, gzip enabled (the ~300 KB bundle was uncompressed on
>   any non-Caddy path), and `X-Robots-Tag: noindex` for the console host.
>   The nginx config was **verified with a real `nginx -t`** in a throwaway
>   `nginx:alpine` container on the VM's compose network.
> - **Rollback-path exposure.** The retired `-NoTls` compose files published
>   `:8000` on `0.0.0.0` (bypassing nginx's headers and body cap, and letting a
>   caller forge the whole `X-Forwarded-For` chain to defeat every per-IP
>   limit) and published plaintext MQTT on `0.0.0.0` with the template default.
>   Both loopback-bound. **The live relay stack was already correct** — this was
>   latent in the disaster-recovery path only.
> - **Dependencies.** (Update 2026-11-15: the python-jose advisories below are
>   resolved, see the 2026-11-15 note at the end of this section.) First clean lockfile re-resolve since 2026-07-21: 9
>   advisories in 4 packages -> **1**, and that one (`ecdsa` PYSEC-2026-1325)
>   has no upstream fix and is unreachable here — it arrives via python-jose and
>   is ES*-only, while `JWT_ALGORITHM` pins HS256 on both encode and decode.
>   `tapo` dropped from the runtime image entirely (nothing under `backend/`
>   imports it). On the frontend, **7 advisories -> 0**: the two that were
>   actually reachable in the shipped bundle were `react-router` (open redirect
>   leading to XSS — which had been cited as *mitigated by* the app's own
>   `safePath.js` guard, weakening that argument) and `socket.io-parser`
>   (zero-attachment memory exhaustion). Fixing the first needed the
>   react-router 6 -> 7 major; every package is now on latest with the full
>   suite (765 tests), eslint and the production build green. CI now installs
>   the **lockfile** — what the image installs — instead of the loose spec, and
>   gained pip-audit, npm audit, gitleaks secret scanning, a frontend
>   `npm run build`, and a CodeQL workflow.
> - **Privacy and data rights (the largest genuine gap).** The product collected
>   name, email, Google identity, charging history, payment references and push
>   subscriptions and had **no Privacy Policy, no Terms of Service, no refund
>   policy, no contact page, no consent at signup, and legal links reachable
>   from exactly one page** (the anonymous marketing homepage — signing in made
>   them disappear). All now exist and are linked from a footer on every
>   surface. Self-service **data export** (`GET /api/auth/me/export`) and
>   **account closure** (`DELETE /api/auth/me`) are implemented: closure
>   ANONYMISES rather than deletes, because every `user_id` FK is
>   `ON DELETE CASCADE` and a real delete would destroy the charging sessions,
>   ledger rows and GST invoices that are the operator's tax records and feed
>   the CPO earnings/payout watermark. See `services/account_closure.py`.
>
> **Deliberately NOT changed** (recorded so they are not re-triaged): the
> container still runs as root — the 2026-08-04 batch built and then reverted
> that because `deploy.ps1` ships only source (it cannot apply the compose half)
> and the live root-owned `firmware_images` volume must be chowned first, so it
> needs a dedicated infra deploy rather than a bundle; and `python-jose` was NOT
> migrated to PyJWT — it is current at 3.5.0 with no advisory of its own, and an
> auth-path swap does not belong in a batch this wide.
>
> **Update 2026-11-16: non-root containers DEPLOYED (15:12Z, prod `ac00d46`).** The
> backend and agent images now run as uid/gid 10001 and the backend service has
> `cap_drop: ALL` plus `no-new-privileges` (relay, tls and prod compose files).
> The prod backend now runs as uid 10001 with CapEff 0 and NoNewPrivs 1 (see
> docs/DEPLOYMENT.md "Non-root containers"). Frontend, db, mqtt and caddy are
> unchanged by design.
>
> **Update 2026-11-15: python-jose replaced by PyJWT.** python-jose 3.5.0
> carries PYSEC-2026-4298 with no fixed release and pulled in `ecdsa`
> (PYSEC-2026-1325). Both are removed (`rsa` and `six` too), and CI's pip-audit
> runs with no ignores. JWTs stay HS256 with `algorithms=["HS256"]` pinned on
> decode. Existing tokens keep working: `backend/tests/test_jwt_compat.py`
> decodes a fixture minted by python-jose.

---

## 1. Committed secrets (ROTATED 2026-07-06)

*Updated 2026-07-06: the secrets below were removed from tracked files
(env-var-ified / untracked) **and rotated at the source**. The old values remain
in **git history** but are now dead. Removing from HEAD was not remediation —
rotation was.*

| File | Secret | Status (2026-07-06) |
|------|--------|--------------------------|
| `deploy/config/amphive_tunnel.conf` **and** `deploy/docs/wireguard_tunnel_setup.md` | WireGuard **private key** | Config untracked + gitignored; the key was *also* hardcoded in the setup doc — now placeholdered. `amphive_tunnel.conf.example` added. **Keypair rotated 2026-07-06.** |
| `scripts/setup_duckdns.sh` | Live **DuckDNS token** | Requires `DUCKDNS_TOKEN` env var. **Token rotated 2026-07-06.** |
| `tools/local_tapo_test.py`, `tools/relay_server.py`, `tools/turn_on.py`, `tools/turn_off.py`, `tools/klap_probe.py` | **Tapo account email + password** | Env-var'd across all five tools, committed `3e20dbd`; read `TAPO_EMAIL` / `TAPO_PASSWORD` / `TAPO_PLUG_IP`. **Password rotated 2026-07-06**, set only in the gitignored `.env` |
| `deploy/scripts/deploy.ps1`, `docker-compose.prod.yml` | DB password (was `amphive_db_admin`) | **Rotated 2026-07-06** (`ALTER USER` on the live DB + `.env`); `deploy.ps1` now **rejects** the legacy value as insecure |
| `deploy/docs/*` (migration / setup / walkthrough) | DB password references | Old literal scrubbed to `<DB_PASSWORD>` placeholders 2026-07-06; password rotated |

✅ The application `.env` files are **gitignored** and *not* committed. Backend
Razorpay/JWT/Tapo secrets live only in the local/VM `.env`, not in the repo.

**Done 2026-07-06:** all four burned secrets — WireGuard keypair, DuckDNS token,
Tapo password, DB password — were rotated at the source. The old values remain in
git **history** but are now dead. **Optional:** scrub history (`git filter-repo` /
BFG + force-push) to purge the dead values entirely.

## 2. Default / weak credentials

- [Mitigated 2026-07-05] `JWT_SECRET_KEY`: the backend now **refuses** a
  missing/known-default secret and generates a random *ephemeral* key instead
  (sessions won't survive restarts until a real secret is set), and
  `deploy.ps1` **aborts the deploy** if `.env` has a missing/short/default
  `JWT_SECRET_KEY`. The old behavior (silently signing with the public literal
  `amphive-dev-secret-change-in-production`) is gone. Still set a strong
  secret in every environment.
- [Rotated 2026-07-06] The PostgreSQL `postgres` user password was rotated on the
  live DB and is set via `.env` `POSTGRES_PASSWORD`; `deploy.ps1` now **rejects**
  the old `amphive_db_admin` literal as insecure. (The dead old value remains in
  git history.)
- [Changed 2026-12-23] The `deploy.ps1` checks in the two items above belonged
  to the script that built on the Google server. The thin deploy does not read
  or check the server's `.env`, so set strong values there by hand.
- [Added 2026-07-08] **JWT revocation.** Tokens were previously irrevocable
  until their 7-day expiry — a leaked token stayed valid. Every token now
  carries the user's `token_version` epoch (`tv` claim), re-checked per
  request; `POST /api/auth/logout` bumped the epoch, killing all of that
  user's tokens server-side ("log out everywhere"; since 2026-11-15 that is
  `POST /api/auth/logout-everywhere` and plain logout is per-device, see the
  next bullets). Expiry is now env-configurable (`JWT_EXPIRY_DAYS`, default
  7). Legacy pre-`tv` tokens are treated as epoch 0 (valid until the first
  revoke), so the change didn't force-log-out existing sessions.
- [Added 2026-11-15] **Sliding token renewal.** The fixed 7-day expiry with no
  refresh signed active users out about weekly per device (prod logs showed
  every forced re-login was a 53-byte expired-token 401 on `/me`).
  `GET /api/auth/me` now also returns a freshly minted token at the user's
  CURRENT `token_version` (only after `get_current_user` has checked the epoch
  and the disabled flag), and the SPA stores it. Revocation is unchanged:
  logout, password reset, admin role change or disable, and account closure
  still kill every token, renewed ones included. Renewal is capped: the
  token carries `auth_time` (the original sign-in) through every renewal and
  `/me` stops re-minting once that is older than `JWT_MAX_SESSION_DAYS`
  (default 90), so a stolen token stays usable for at most that long, less if
  the epoch is bumped first (log out, or reset the password). The token a
  renewal replaced stays valid until its own `exp`. The SPA also no longer drops
  the token when `/me` fails at boot with a timeout, network error or 5xx;
  only a 401/403 signs out there.
- [Added 2026-11-15] **Per-device logout (`sid` claim + `revoked_sessions`).**
  Every sign-in (password login, email verification, Google callback) mints a
  random 128-bit session id carried as the `sid` claim through every `/me`
  renewal. `POST /api/auth/logout` now revokes only that sid: it inserts a
  `revoked_sessions` row (migration `0042_revoked_sessions`) and commits it before a best-effort prune of expired rows, so a
  cleanup failure can never cost the revocation. All four token-accepting
  paths reject a revoked sid with one primary-key lookup and no cache:
  `get_current_user` (401, the same "Session has been revoked" detail and
  `WWW-Authenticate` header as a `token_version` mismatch),
  `get_current_user_optional` (degrades to anonymous, exactly like a
  `token_version` mismatch there, since public endpoints never 401), Socket.io
  `connect` (refused) and the per-event socket re-auth (force-disconnect). The
  lookup runs after the `tv` check and only for tokens that carry a sid.
  Every existing `token_version` bump is unchanged and still kills every sid:
  `POST /api/auth/logout-everywhere`, password reset, admin role change or
  disable, account closure, and the first Google link. A row's `expires_at`
  is `auth_time + JWT_MAX_SESSION_DAYS + JWT_EXPIRY_DAYS` (past it no token of
  that session can be valid), floored at the presented token's own `exp` and
  at now + `JWT_EXPIRY_DAYS` so a later cut to either setting cannot prune a
  row early. The sid is never logged or returned. Residuals and operational
  limits:
  - **"This device" means this portal in this browser.** The driver app and
    the CPO console are separate origins with separate storage, so a user
    signed in to both holds two sessions, and logging out of one leaves the
    other signed in (one logout used to kill both). If you think someone
    else has your session, use **Log out everywhere** (driver Account page;
    CPO Settings for cpo and admin users) or reset your password. Your own
    habitual Log out no longer kills a stolen copy of a different session.
  - **Legacy tokens.** A token minted before this change has no sid; its
    logout falls back to the global bump (`scope:"all"`), and renewal never
    upgrades it to a sid (a copy taken before deploy would otherwise outlive
    a later per-device logout). Such sessions age out at the
    `JWT_MAX_SESSION_DAYS` cap or the next sign-in.
  - **Idle sockets.** A revoked sid's already-open socket keeps receiving
    `user_{id}` pushes until it next interacts (subscribe / unsubscribe) or
    disconnects, the same residual the `token_version` model has. The tab
    that logs out closes its own socket.
  - **Rollback un-revokes per-device logouts.** Pre-feature code ignores the
    sid claim, so after an image rollback every token whose session was
    revoked per-device (and that has not hit `exp`) works again and can be
    renewed. Before starting the old image, run on the owner connection:
    `UPDATE users SET token_version = token_version + 1 WHERE id IN (SELECT DISTINCT user_id FROM revoked_sessions WHERE expires_at > now());`
    This turns every live per-device revocation into a global one for the
    affected users (it also signs them out on their other devices: the price
    of rolling back). The migration's `downgrade()` runs the same statement
    before dropping the table. See [DEPLOYMENT.md](DEPLOYMENT.md).
- [Added 2026-08-04] **Least-privilege DB runtime role (privilege separation).**
  `DATABASE_URL` is the OWNER connection (superuser in prod) and is now used
  ONLY for migrations + one-time role provisioning. When `APP_DB_PASSWORD` is
  set, every request session connects instead as a NON-superuser role
  (`APP_DB_USER`, default `amphive_app`) holding only SELECT/INSERT/UPDATE/DELETE
  — it cannot DROP/ALTER tables, so a future SQLi caps out at row-level DML
  rather than schema loss or `COPY..TO PROGRAM` RCE. The app provisions the role
  idempotently at startup (create-if-missing, refresh password, GRANT DML +
  ALTER DEFAULT PRIVILEGES for future migration tables) on the owner connection,
  then verifies the runtime connection before serving (`backend/database/db.py`
  `init_db` / `_provision_runtime_role`). Safe-inert if `APP_DB_PASSWORD` is
  unset (identical to prior behavior); the startup log states whether separation
  is ACTIVE. Role name is validated as a plain SQL identifier and the password
  is quoted server-side (`format('%L')`) — never string-built into DDL.

## 3. Open / unauthenticated surfaces

- [Resolved 2026-07-11, **deployed + verified in prod**] **Web tier served
  plain HTTP.** The SPA, API, and Socket.io were served http-only on `:80` —
  logins, JWTs, and the Razorpay checkout traveled cleartext. `deploy.ps1`
  now ships a **Caddy TLS front door by default** (`docker-compose.tls.yml`):
  auto-renewed Let's Encrypt cert for `CADDY_DOMAIN` (`.env`; Caddyfile
  generated on the VM), HTTP→HTTPS redirect for the domain, and the frontend
  container no longer publishes a host port (Caddy is the only public web
  entrypoint). Bare-IP/unknown-Host requests are **served** (plain http)
  rather than redirected, so a DNS outage can't take the site down. CORS /
  Socket.io allowlists already carried the https origins; firewall rule
  `allow-amphive-https` (tcp:443) added. **Verified live:** `https://` 200
  with a validated LE cert (CN `amphive.duckdns.org`, expires 2026-10-09,
  auto-renew), domain http→https 308, `/api` + Socket.io over https, CPO
  login; broker + both gateways unaffected. The rollout rode out a real
  **DuckDNS authoritative-nameserver outage** (~1 h; Caddy auto-retried the
  cert in — incident log: `deploy/docs/web_tls_rollout.md`). Rollback:
  `deploy.ps1 -NoTls`. **Follow-ups completed 2026-07-11:** tcp:8000 dropped
  from `allow-amphive-ports` (the backend's direct plain-HTTP port; the SPA
  reaches the API via the frontend nginx proxy, so nothing public needed it —
  :8000 stays published for VM-local debugging over SSH), and **HSTS**
  (`Strict-Transport-Security: max-age=31536000`) added to the generated
  Caddyfile's domain block. **[Resolved 2026-07-20]** DuckDNS replaced with a
  real domain — `amphive.app` / `cpo.amphive.app` are live (see §6); the CORS
  / Socket.io allowlists have also been trimmed of the raw-IP origins.
- **MQTT broker** — *closed as of 2026-07-20.* It *used* to be
  anonymous and reachable on **1883 from `0.0.0.0/0`** — anyone could
  publish/subscribe, send plug `ON`/`OFF`, and **forge telemetry that
  feeds billing**. Since then: public exposure closed 2026-07-06, auth
  enforced 2026-07-07, TLS listener added 2026-07-08, and the public **8883
  direct-MQTT path** hardened with per-gateway credentials + topic ACLs
  2026-07-10 (details below). **[Resolved 2026-07-20]** the plaintext 1883
  listener is no longer host-published; direct-MQTT gateways use 8883 only.
  - [Done 2026-07-06] MQTT now binds to the VM overlay IP `100.87.241.70`
    (`MQTT_BIND_IP` in `.env`), and the GCP firewall rule was restricted to
    tcp:80 + tcp:8000 — **1883 is no longer publicly reachable**. The ESP32
    connects over the overlay and the backend uses the internal compose network,
    so nothing needs the public port. The unused websocket port 9001 is no longer
    published.
  - [Done 2026-07-07] Broker **auth is enforced**: `allow_anonymous false` +
    `password_file` (generated on the VM by `deploy.ps1` from `MQTT_USERNAME` /
    `MQTT_PASSWORD` — backend client — and `MQTT_GW_USERNAME` /
    `MQTT_GW_PASSWORD` — shared gateway account — in `.env`, all validated
    alphanumeric). The compose healthcheck authenticates; the backend sends
    its credentials via env; the firmware presents NVS `mqtt_user`/`mqtt_pwd`
    (provisioned via the portal's optional MQTT fields — a credential-less
    gateway can no longer connect). **Verified in prod:** anonymous
    `mosquitto_sub` → `Connection Refused: not authorised`; backend + the
    real ESP32 reconnected authenticated and telemetry flows.
  - [Added 2026-07-08, rollout in progress] Broker **TLS** listener on **8883**
    (`mosquitto.conf`): a self-signed CA + server cert
    (`deploy/config/gen_mqtt_certs.sh`); the gateway firmware embeds the CA and
    validates the broker cert (chain + IP SAN — dates aren't checked, no clock
    needed). Server-auth only; clients still present username/password.
    Rollout is staged for safety: the plaintext **1883** listener stays up
    during the transition (backend on the internal Docker network; OTA-
    rollback target for gateways), and is bound internal-only once every
    gateway is confirmed on 8883.
  - [Done 2026-07-10] **8883 is deliberately PUBLIC — the direct-MQTT path.**
    The overlay proved fragile for devices behind symmetric NAT (DISCO
    hole-punching fails; see §7), so the transport is now a plain **outbound**
    MQTT/TLS connection: devices/agents dial `mqtts://8.231.81.12:8883` (the
    Google VM's static IP at the time, since released; GCP rule
    `allow-amphive-mqtts`), which traverses
    any NAT/CGNAT without STUN/DERP/port-forwards. The trust the tailnet used
    to provide implicitly is now explicit:
    * **TLS**: server cert (SANs `100.87.241.70` + `8.231.81.12`) chained to
      the AmpHive CA; CA regenerated 2026-07-10 with proper
      `basicConstraints`/`keyUsage` extensions (Python 3.13 strict validators —
      i.e. the AmpHive Agent — reject a CA without them). Firmware embeds the
      new CA from 1.3.0.
    * **AuthN**: `allow_anonymous false` + passwd file. **Per-gateway accounts**
      (username == gateway_id) via `deploy/scripts/add_gateway_user.ps1`;
      the passwd file survives redeploys (no more `-c` truncation). The shared
      `amphive-gateway` account was **retired 2026-07-10** — every device has
      its own account (real ESP `1cc3abb4fb54`, fake plug `fakeplug-gw-01`),
      and `deploy.ps1` no longer provisions a shared one.
    * **AuthZ**: mosquitto **topic ACLs** (`mosquitto_acl`, generated on the VM
      by `deploy.ps1`): backend → `amphive/#` + `$SYS` read; per-gateway
      accounts → `pattern readwrite amphive/gateways/%u/#` (a gateway can only
      touch its own subtree — no cross-site forgery). The old shared broad
      grant (`amphive/gateways/#`) is **gone**. Verified 2026-07-10: an account
      subscribed to another gateway's telemetry receives nothing.
      *Ops note:* the ACL/passwd files are **bind-mounted**, so edit them
      **in place** (mosquitto_passwd / `tee`) — replacing via `mv` swaps the
      inode and the running broker keeps the old file until restarted.
    **Verified in prod 2026-07-10:** TLS 1.3 handshake from the public internet
    validates against the CA (strict mode); anonymous and bogus credentials
    both get `not authorised`; backend, fake plug, and the real ESP32 all
    stayed connected under the ACLs. The overlay 1883 listener is unchanged
    (legacy/transition + backend-internal).
  - [Hardened + rolled out 2026-07-10] **OTA image
    transport + signing.** Both halves of the earlier TODO are implemented
    (fw ≥ 1.4.0):
    * **HTTPS-only images**: hosted on the public-read GCS bucket
      `gs://amphive-fw-2` (`https://storage.googleapis.com/amphive-fw-2/...`,
      public-CA cert the firmware's Mozilla bundle validates; public-read
      user-approved 2026-07-10 — images hold no secrets and are signed).
      Plain `http://` is refused by the firmware
      (`CONFIG_ESP_HTTPS_OTA_ALLOW_HTTP` removed + an explicit scheme check
      in `ota_update_start`) *and* by the backend
      (`CpoGatewayOtaRequest` now requires `https://`).
    * **Signed OTA** (signed-app verification *without* secure boot, ECDSA
      scheme v1, `CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT`): the device
      rejects any update lacking a valid signature from
      `firmware/secure_boot_signing_key.pem` (gitignored; **back it up** —
      losing it strands fielded devices on USB reflash). A
      valid-but-malicious image from a MITM or a compromised bucket no longer
      installs. No eFuses burned; boot-time verification stays off (full
      secure boot remains a possible future step).
    **Rolled out 2026-07-10:** the real gateway was OTA'd to the signed
    `1.5.0-direct` image over https, and the backend `^https://` validation
    is deployed (see `deploy/docs/ota_image_publishing.md`). Pre-1.4.0
    firmware ignores the signature trailer, so the migration jump installed
    cleanly; from 1.4.0 on, only signed images install.
  - [Changed 2026-11-29] **Images are on the server's disk**, not in a Google
    bucket: `fw-nginx` serves the `firmware_images` volume read-only at
    `https://fw.amphive.app:8443/`, public and unauthenticated by design. The
    on-device signature check is the trust anchor, as before. The bucket items
    above and below are history.
  - [Added 2026-08-04, feat/admin-dashboard] **Backend-hosted OTA images —
    intentionally public.** `GET /api/firmware/images/{filename}`
    (`routers/firmware_images.py`, serving images uploaded via
    `POST /api/admin/firmware-releases/upload`) is deliberately
    **unauthenticated** — parity with the public-read GCS bucket above
    (images hold no secrets; the on-device **ECDSA app signature** is the
    trust anchor, not the transport). The route is filename-whitelisted
    (regex) and path-contained (no traversal); upload itself is admin-only
    and validates the ESP image header before storing.
- [Added 2026-07-10, fw 1.5.0] **Unauthorized-use safety control.** The plug's
  physical button and the Tapo app are control paths that bypass AmpHive
  entirely — a relay could be energized with no authorized session (free,
  unmetered power). The firmware now enforces this locally: with no active
  session, a relay found ON is forced OFF every telemetry cycle and raised
  (once per episode) as a **critical `UNAUTHORIZED_ON` event** surfaced to the
  operator (`gateway_events` table → `GET /api/cpo/events`) — a defense
  against out-of-band plug activation.
- [Fixed + deployed 2026-07-06, **domain + allowlist updated 2026-07-20**]
  **CORS** is restricted to an explicit allowlist (localhost, `amphive.app` /
  `cpo.amphive.app`; the raw-IP/DuckDNS origins have been trimmed) with the
  wildcard removed, in `backend/main.py:187`. Verified in prod: an allowed
  origin is echoed, a foreign origin gets no `Access-Control-Allow-Origin`
  header.
- **`/api/payments/webhook`** is unauthenticated by design but HMAC-gated. It now
  auto-credits coins on `payment.captured`; abuse via replay is mitigated by the
  HMAC signature check plus idempotency on `razorpay_payment_id`, but a leaked
  `RAZORPAY_WEBHOOK_SECRET` would allow forged credits — keep it secret and rotate
  if exposed.
- [Resolved 2026-07-11] ~~**Backend trusts the payload `plug_id`.**~~
  `_persist_telemetry` now verifies the claimed plug belongs to the topic's
  gateway (`plug.gateway_id == <topic gateway>`) and drops foreign/unknown
  claims with a warning; the raw `telemetry_readings` enqueue sits behind the
  same check, so neither billing totals nor history can be written across
  gateways. Ingestion casts are also guarded now (int `plug_id`, try/except
  floats, NaN/inf rejected — TD#25). Residual: the in-memory live-stream
  store is fed before the DB check (UI display only, no billing effect).
  (Found by the 2026-07-06 audit; TECH_DEBT #25, §8.5.)
- [Resolved 2026-07-10] ~~**Firmware safety alarms are never consumed.**~~ The
  backend now subscribes `amphive/gateways/+/alarms`; alarms persist as
  `gateway_events` rows and feed the CPO events API (verified live in prod).
  (Found by the 2026-07-06 audit; TECH_DEBT #21.)

## 4. AuthZ gaps

- [Resolved 2026-07-02; hardened 2026-07-09] **Live-telemetry auth.** The old
  SSE transport (retired 2026-07-07) authenticated via a `?token=` query
  parameter, and the note here proposed a short-lived single-use ticket to
  keep the JWT out of URLs. Moot now: Socket.io (the sole transport) carries
  the JWT in the **auth payload of the CONNECT packet body**, and the
  backend's leftover query-string token fallback — which no client used —
  was **removed 2026-07-09** (`socketio_manager.py:connect`), so a full JWT
  can no longer appear in proxy/access logs via the URL. Session ownership
  is still verified per subscription, and (since 2026-11-15) so is session
  state: `subscribe_session` on a session that is no longer ACTIVE gets one
  `completed` frame built from that session's own row and no stream. The
  live stream is keyed by plug, so before this a driver who subscribed to
  their own finished session saw the next driver's live power, energy and
  cost on that plug.

> RBAC across the `/api/cpo/*` surface is now enforced (`require_role`) — see
> [§7](#7-recently-fixed).

## 5. Data-integrity gaps

- [2026-07-09] Wallet writes are now **atomic DB-side updates** centralized in
  `backend/services/wallet.py` (credits: `UPDATE … SET coin_balance =
  coin_balance + :n RETURNING`; debits: fresh column read under `FOR UPDATE`
  + clamped write). Implementing the long-noted "consider a single atomic
  UPDATE" hardening surfaced that it was a **real lost-update bug**, not just
  hygiene: the request session already holds the auth-loaded `User` in its
  identity map, and SQLAlchemy returns that cached instance — stale balance
  and all — from a later `select(User).with_for_update()`, so the old
  read-modify-write silently overwrote any credit/debit committed between
  auth and the lock (e.g. a webhook top-up landing while a stop request was
  in flight). The logout `token_version` bump had the same shape and is also
  DB-side now. Postgres-backed regression tests: `backend/tests/test_wallet.py`
  (run in CI; local dev boxes run no DB by policy).
- [2026-07-06] Money columns migrated from `Float` to `Numeric(12,2)` (Decimal),
  and all wallet math goes through `services/money.to_money` — float rounding
  drift is closed.
- [2026-07-07] **DB-level non-negative-balance CHECK is in place**: Alembic
  revision `0002_wallet_non_negative` adds `ck_users_coin_balance_non_negative`
  on `users.coin_balance` (clamping legacy negative rows to 0 first), so no
  write path — buggy or otherwise — can drive a wallet negative.
- [2026-07-06] The `stop_charging_session` ledger now debits only what the wallet
  holds (`min(final_cost, balance)`) and records that same delta in `amount` /
  `balance_after` / `coins_spent`, so the ledger reconciles even when a bill
  exceeds the balance (the forgiven shortfall is logged).
- [Closed 2026-07-12] **Forgiven-overage leak closed for held sessions
  (MARKET_GAP_ANALYSIS.md §3 "Authorization hold").** The item above meant a
  session could start on a flat `MIN_START_BALANCE_COINS` floor and then bill
  past whatever the wallet actually held, with the shortfall simply forgiven
  — a real revenue leak, not just a display nit. `POST /api/sessions/start`
  now sizes a session-scoped authorization hold up front
  (`ChargingSession.hold_coins`, Alembic `0013_auth_holds`):
  `min(available_balance, max_kwh × rate)`, where `available_balance`
  (`services/wallet.py`) is `coin_balance` minus what the driver's OTHER
  ACTIVE sessions already hold — computed under the same user-row lock the
  start path already takes, so two concurrent starts can't double-reserve
  the same coins. `finalize_charging_session` then debits
  `min(final_cost, hold_coins)`, so a held session's bill can never exceed
  what it reserved; any unspent remainder is released with no money
  movement (the hold was always logical, never a real debit — `coin_balance`
  and its non-negative CHECK are untouched by holds). The mqtt_manager
  balance-exhaustion auto-stop also switched from the driver's whole wallet
  balance to the session's own hold, so one session can't be kept alive past
  its reservation by a sibling session's unspent balance. **Residual:**
  legacy sessions predating this migration (`hold_coins IS NULL`) keep the
  old floor-only/forgiven-overage behavior — the leak is closed going
  forward, not retroactively. Tests: `backend/tests/test_auth_holds.py`.

## 6. Operational notes

- [2026-11-29, moved] **Hosting on Oracle Cloud** (Mumbai). Facts that matter
  for security (details: [deploy/docs/oracle_server.md](../deploy/docs/oracle_server.md)):
  * **The server's address is public.** `mqtt.amphive.app` and `fw.amphive.app`
    are DNS-only records, so the Cloudflare proxy on the web hostnames does not
    hide the origin.
  * **SSH is open to the internet with keys only** (password and
    keyboard-interactive login are off). Losing `~/.ssh/oci_amphive` loses
    access; anyone who copies it gets the server.
  * **Scripts pin the server's host keys** (`deploy/config/prod_known_hosts`,
    `StrictHostKeyChecking=yes`), so a different machine answering at that name
    or address is refused. After a rebuild, verify the new keys before
    replacing the file.
  * **saans, another app of the owner, shares the server and its Caddy** since
    2026-12-25. It runs unprivileged in its own container, on a network that
    `db` and `mqtt` are not on. The two apps still share one kernel, CPU and
    memory.
  * **Photos and firmware images are on the server's disk** (Docker volumes
    `plug_photos` and `firmware_images`), not in object storage. Photos stay
    private: no web server serves that folder, only the gated API route. Photo
    storage is built (2026-12-23) but not deployed; until then photo uploads
    and admin firmware uploads fail.
  * **An address given up by a cloud provider must be removed from scripts at
    once.** It can be handed to a stranger, and a script that still dials it
    would hand over commands, files or a password. Every Google address is in
    that state. A gateway that still hard-codes one is protected only by broker
    certificate validation against the AmpHive CA.
  * **Backups are not yet off the server.** The nightly dump sits on the same
    disk as the database. The 2026-12-23 batch adds a write-only upload link (a
    leaked link must not allow reading or deleting) and a pull to the owner's
    laptop. Its config archive holds `.env` and the broker password files, so
    treat every copy as a secret.
- [Added 2026-09-28, **LIVE**; written for the Google server, the proxy and
  trust model carried over] **Cloudflare
  front door + client-IP trust model.** `amphive.app` / `cpo.amphive.app`
  moved behind Cloudflare's free HTTP proxy to cut latency for Indian users
  (origin is a `us-west1` e2-micro, ~240 ms RTT to India). `mqtt.amphive.app`
  and `mail.amphive.app` are **deliberately not proxied**, they stay
  DNS-only / grey-cloud, because MQTT 8883 and SMTP/IMAP cannot traverse
  Cloudflare's HTTP-only proxy. Cloudflare's nameservers answer for the zone
  since 2026-09-28 (registrar still name.com). Verified end to end: a request
  via Cloudflare and one direct to the origin both reached frontend-nginx
  with `X-Forwarded-For` = the real client IP.

  **Trust model:** Caddy's global `trusted_proxies` now lists Cloudflare's
  published edge ranges plus `client_ip_headers CF-Connecting-IP`, and every
  `reverse_proxy` sets `header_up X-Forwarded-For {client_ip}`
  (`deploy/relay/Caddyfile`). From a
  request that genuinely arrived via Cloudflare, Caddy trusts
  `CF-Connecting-IP` only because the peer is in those ranges, and writes the
  upstream XFF as that one vouched address, any XFF the visitor tried to
  prepend is discarded. **The origin IP is still publicly reachable
  directly** (the GCP firewall was **not** locked to Cloudflare's ranges on
  80/443, deliberately: `mail.amphive.app`'s Let's Encrypt HTTP-01
  certificate issuance needs :80 reachable directly, not routed through
  Cloudflare, and locking the firewall to CF ranges would break it). A direct
  hit on the origin is still handled correctly by the trust model: Caddy sees
  an untrusted peer, ignores any `CF-Connecting-IP` header the caller sends,
  and falls back to the real TCP peer address for XFF, so a direct caller
  cannot spoof identity to poison `backend/services/rate_limit.py`'s per-IP
  buckets either. Either way Caddy still appends exactly one XFF hop and
  frontend-nginx appends the other, so `TRUSTED_PROXY_HOPS=2` needed **no
  change**, only its topology comments were updated. Verified with `caddy
  validate` + reload against the live Caddyfile, and the XFF/CF-Connecting-IP
  semantics tested on caddy v2.11.4 in a throwaway container. Cloudflare
  dashboard settings (SSL/TLS Full (strict), Always Use HTTPS off, Rocket
  Loader/Email Obfuscation/Bot Fight Mode off, WebSockets on) and the
  reasoning for each are recorded in
  [DEPLOYMENT.md](DEPLOYMENT.md#cloudflare-front-door-amphiveapp-cpoamphiveapp-added-2026-09-28).
- **Older docs record several VM addresses.** All of them are released (see
  above). Reach the server by name (`mqtt.amphive.app`) with the pinned host
  keys.
- **Firmware control plane defaults to Tailscale's public servers**, not the
  self-hosted Headscale, unless the host constants are overridden.

## 7. Recently fixed

*Previously listed as gaps here; kept for context so older references don't
read as still-open.*

**2026-07-06:**

- **All burned secrets rotated at the source** — WireGuard keypair, DuckDNS token,
  Tapo password, and DB password regenerated; the old values in git history are
  now dead, and the old DB-password literal was scrubbed from the deploy docs.
- **MQTT taken off the public internet** — broker bound to the overlay IP
  `100.87.241.70`; GCP firewall restricted to tcp:80/8000 (1883 no longer public).
- **CORS locked to an allowlist** in `backend/main.py` (wildcard removed) —
  committed and deployed to prod (verified: allowed origin echoed, foreign
  origin gets no ACAO header).
- **Money → `Numeric(12,2)`** across the wallet columns, math via
  `services/money.to_money` — float rounding drift closed.
- **Ledger reconciliation fix** in `stop_charging_session` — debits only the
  available balance and records a matching `amount`/`balance_after`.

**2026-07-05:**

- **Client-controlled payment amount (wallet inflation).** `/api/payments/verify`
  used to credit `amount_inr` straight from the request body — the Razorpay
  checkout signature covers only `(order_id, payment_id)`, *not* the amount, so
  a user could pay ₹10 and claim ₹10,000. The endpoint now fetches the payment
  from Razorpay's API and credits the confirmed captured amount, rejects
  order/payment mismatches, and refuses to credit a payment whose order was
  created for a different user. Covered by `backend/tests/test_payments.py`.
- **Insecure JWT defaults removed** (see §2) — backend + deploy.ps1 both refuse
  known-default/weak secrets.
- **Secrets stripped from tracked files** (see §1) — `tools/*` env-var'd and
  committed (`3e20dbd`); the WireGuard private key was also removed from
  `wireguard_tunnel_setup.md`. **Tapo password rotated**; the WireGuard keypair,
  DuckDNS token, and DB password still need rotation at the source.

**2026-07-02:**

- **RBAC is enforced.** `require_role("cpo","admin")` (`backend/services/rbac.py`)
  gates every `/api/cpo/*` route and checks the live DB role, not just the token.
- **Unauthenticated provisioning removed.** The old `POST /api/gateways/register`
  and `POST /api/plugs/register` are gone; provisioning now happens through the
  tenant-scoped, RBAC-gated `POST /api/cpo/gateways` / `POST /api/cpo/plugs`.
- **Wallet updates are row-locked** (`SELECT ... FOR UPDATE`) in the stop, verify,
  and webhook paths — no more balance race.
- **Webhook auto-credit is idempotent** — dedupes on `razorpay_payment_id` so the
  `/verify` and webhook paths can't double-credit.
- **SSE connection is authenticated** — the frontend passes `?token=` query parameter, and the backend validates the JWT and checks ownership.

---

## 8. Firmware / gateway device security & backend follow-up gaps (2026-07-06 audit)

*Found by the 2026-07-06 follow-up audit; statuses re-checked 2026-07-11 when
the audit merged (the 2026-07-08…11 work resolved §8.3 and half of §8.6). The
still-open device items remain the highest-severity gaps in the project — an
attacker with brief Wi-Fi proximity or physical access to a gateway can take it
over or harvest the owner's Tapo account. Ordered by severity.*

### 8.1 ~~Provisioning portal is an open, unauthenticated door~~ — **RESOLVED (fw 1.6.0)**

- Was: the setup Access Point was `WIFI_AUTH_OPEN` and `/save` required no
  authentication — anyone in Wi-Fi range during provisioning could sniff the
  submitted Tapo/Wi-Fi/MQTT secrets over open air or POST arbitrary config
  (full device takeover).
- **Fixed in fw 1.6.0** (`firmware/main/main.c`): a per-device **setup code**
  (10 chars, `esp_random()`, persisted in NVS, printed over serial at every
  portal start for the unit label) is now (a) the **WPA2 passphrase** of the
  setup AP — submitted secrets are never on open air — and (b) a required,
  constant-time-checked token on **`/save`** (wrong code → 1 s throttle + 403,
  nothing written), guarding against other clients already on the setup AP.
  The portal runs **AP-only** (no STA interface — reachable exclusively via
  the setup AP) and the device **reboots after 10 min of portal inactivity**.
  Note the MAC-derived password suggested in the original fix was rejected:
  the softAP BSSID broadcasts the MAC, so a random persisted code is used
  instead.
- Deployment note: fleet units OTA'd to ≥ 1.6.0 generate their code the first
  time the portal next runs; it is read over serial (`idf.py monitor`) —
  label units at reflash/RMA time.
- Residual: the code is printed on serial and stored in plaintext NVS — both
  require physical access, which is §8.2's flash-encryption territory.

### 8.2 No flash encryption — NVS secrets are extractable — **HIGH, config prepared (not burned)**

- `CONFIG_SECURE_FLASH_ENC_ENABLED` and full `CONFIG_SECURE_BOOT` are **unset on
  every device.** The Wi-Fi password, the full **Tapo account email + password**,
  and the gateway's MQTT credentials sit in **plaintext NVS**, readable with
  `esptool read_flash` given brief physical access — the victim's entire Tapo
  account plus a credential that impersonates this gateway (scoped to its own
  topic subtree by the broker ACLs, see §8.3).
- Improved since the audit: **OTA images are signed** (ECDSA
  verify-on-update, `sdkconfig.defaults`, fw ≥ 1.4.0) and HTTPS-only, so flash
  extraction doesn't enable a malicious-update path; the overlay auth key no
  longer exists on-device (direct MQTT, 2026-07-10).
- **Config prepared 2026-07-16 (not yet burned).** An opt-in encrypted-build
  recipe now exists in-repo — `firmware/sdkconfig.flashenc`
  (`CONFIG_SECURE_FLASH_ENC_ENABLED` Development mode + `CONFIG_NVS_ENCRYPTION`)
  and `firmware/partitions_ota_enc.csv` (adds the `nvs_keys` partition). It is
  **not** wired into the default build, so the routine OTA path is unchanged.
  **Key point:** on ESP32, flash encryption alone does NOT encrypt `nvs` — NVS
  encryption + the `nvs_keys` partition is what actually protects the secrets;
  both are enabled together by the fragment. Burning is per-device, **serial-only
  (not OTA-deliverable), and irreversible** — Development mode is chosen to keep a
  serial-reflash escape hatch; Release mode only after validation. Full procedure,
  irreversibility caveats, and the signing-key-loss brick risk:
  [deploy/docs/firmware_flash_encryption.md](../deploy/docs/firmware_flash_encryption.md).
- **Remaining:** an operator burn on a sacrificial dev unit, then rollout; Secure
  Boot v2 (boot-time verification) is a separate later step.

### 8.3 ~~Reusable overlay key + anonymous broker = forge anything~~ — **RESOLVED 2026-07-10**

- Was: an extracted/sniffed overlay key joined the attacker to the tailnet,
  where the broker was anonymous with no ACLs — forged telemetry or `ON`/`OFF`
  for **any** plug/gateway.
- The fix shipped as part of the direct-MQTT pivot (see §3): devices no longer
  hold overlay keys at all; the broker enforces **per-gateway credentials**
  (username == gateway_id, shared account retired), **topic ACLs**
  (`pattern readwrite amphive/gateways/%u/#` — a gateway can only touch its own
  subtree), and **TLS** on the public 8883. Verified in prod 2026-07-10.
- Residual risk: a credential extracted via §8.1/§8.2 still impersonates *that
  one gateway* within its own subtree — which is why the backend-side
  `plug.gateway_id` check mattered (shipped 2026-07-11, see §3).

### 8.4 Boot-time fallback into the portal — **MEDIUM→LOW, open (exposure reduced fw 1.6.0)**

- On boot with Wi-Fi down, the device drops into the provisioning portal
  (`firmware/main/main.c`). An attacker who deauths/jams the STA link and
  forces a reboot lands the gateway in the portal.
- **Reduced since fw 1.6.0** (§8.1 fix): the portal an attacker lands the
  device in is now WPA2-locked + setup-code-gated (nothing to sniff or POST
  without the label code), and the device **reboots and retries STA after
  10 min of portal inactivity** instead of sitting in the portal forever —
  transient Wi-Fi loss now self-heals. Residual: a jamming attacker can still
  keep the gateway offline (that's inherent to radio) and the setup AP
  beacons during each 10-min window.
- **Runtime give-up fixed fw 2.5.0** — before 2.5.0 this self-heal only
  covered *boot-time* loss: a Wi-Fi outage while the gateway was already
  running (router reboot, or a jam lasting past `MAXIMUM_RETRY` quick
  retries) permanently stopped STA reconnection — the device stayed offline
  even after the AP returned, until a manual power cycle (a cheap persistent
  DoS: jam for ~a minute, walk away). Fw ≥ 2.5.0 redials every 10 s forever
  and, if the outage exceeds 1 h, reboots (never mid-charging-session) into
  the boot-time retry loop above.
- **Remaining fix:** require a physical button-hold to enter provisioning
  instead of auto-opening it on Wi-Fi loss; keep retrying STA otherwise.

### 8.5 Multi-plug refactor — **DONE 2026-07-12, stayed security-safe** (code-complete + builds clean, on-device verify pending); backend-pushed roster added 2026-07-15 (fw 2.0.0-direct)

The single-plug → multi-plug refactor (TECH_DEBT #20) touched this surface. Each
guardrail below was honored — recorded here so the invariants are auditable:

- **Per-plug KLAP session + meter (done).** `tapo_protocol.c` no longer holds a
  global `s_sess` / `s_energy_wh`; each plug gets an opaque `tapo_plug_t` with its
  own KLAP handshake/session (keys, cookie, seq) and its own energy integrator +
  mutex, so plug A's crypto/session can't be reused to act on plug B. The shared
  Tapo *account* `auth_hash` stays global (one account owns every plug — that is
  not a per-plug secret).
- **Backend-pushed retained roster, no secrets/static roster on device
  (fw 2.0.0-direct, 2026-07-15).** The gateway learns each plug's IP from the
  backend's **retained** plug roster on `amphive/gateways/{gw}/config`
  (`{plug_id, local_ip, max_current_a}` — no plug name, no secrets), delivered
  live on subscribe; the ON/OFF `local_ip` is kept as a refresh/back-compat
  fallback. Nothing plug-specific is baked into the device at provisioning time
  — the old captive-portal "Target Plug IP" field, its `target_plug` NVS key,
  and the boot-time provisional slot were **removed**. The roster rides the
  gateway's own already-authorized subtree, so it is no different, security-wise,
  from the commands the gateway already receives.
- **Broker ACLs stay per-gateway (unchanged).** Still
  `pattern readwrite amphive/gateways/%u/#` (per-gateway, live since 2026-07-10);
  one gateway legitimately drives several plugs under its own subtree, so no ACL
  change was needed or made — the retained `.../config` roster topic falls inside
  the same grant.
- **Backend `plug.gateway_id == <topic gateway>` check preserved.** The
  2026-07-11 ownership check (§3) is untouched: multi-plug telemetry already
  carries a per-plug `plug_id` and is validated against the topic gateway, so a
  gateway still can only report for plugs it owns. `_persist_telemetry` was not
  weakened.

### 8.6 Backend authn hardening — **RESOLVED**

- ~~**JWT: 7-day expiry, no revocation/blacklist**~~ **Resolved 2026-07-08**:
  tokens carry a per-user `token_version` epoch re-checked each request;
  logout revokes server-side, and expiry is env-configurable
  (`JWT_EXPIRY_DAYS`), see §2. Since 2026-11-15 the expiry slides
  (re-minted on every `GET /api/auth/me`, capped at `JWT_MAX_SESSION_DAYS`
  from the original sign-in), and logout is per-device (`sid` claim +
  `revoked_sessions`) with a separate log out everywhere, see §2.
- ~~**No rate limiting** on `/api/auth/login` and `/api/auth/register`~~
  **Resolved 2026-07-11**: both endpoints enforce an in-process
  sliding-window limit per client IP (`backend/services/rate_limit.py`;
  429 + `Retry-After`). Defaults 10/min (login) and 10/hour (register),
  env-tunable via `LOGIN_RATE_LIMIT` / `REGISTER_RATE_LIMIT`. Client IP is
  the first `X-Forwarded-For` entry — trustworthy behind Caddy with the
  public :8000 port closed; in the `-NoTls` rollback stack it is forgeable,
  which only lets an attacker shard their own limit. Single-process by
  design (one uvicorn container); counters reset on restart. Distributed
  (multi-IP) attacks are out of scope for this tier. Tests:
  `backend/tests/test_rate_limiting.py`.
- ~~**No per-account rate limiting**~~ **Resolved 2026-08-02**: the per-IP
  limiters above leave one gap — a single account rotating source IPs is
  invisible to a limiter keyed on IP alone. `account_rate_limit_dependency`
  (keyed by `user.id`, via `get_current_user`) and
  `login_account_rate_limit_dependency` (keyed by normalized email, since
  `/login` has no authenticated user yet) layer a second, account-scoped
  limiter ON TOP of the existing per-IP ones — neither replaces it — on
  session start/stop, payment order creation, CPO offline top-up creation,
  and login. Same 429 + `Retry-After` shape; the login variant's copy is
  byte-identical to the per-IP login limiter's so it adds no
  account-enumeration oracle. Env-tunable via `*_ACCOUNT_RATE_LIMIT`
  (`backend/services/rate_limit.py`, `deploy/config/.env.template`).
- ~~**No blanket rate limit on the rest of the API**~~ **Resolved
  2026-08-02**: the dedicated rules above only cover auth and the money
  paths — every other endpoint could be hammered freely (scraping, probing,
  DB exhaustion). `api_rate_limit_middleware` now applies a per-IP sliding
  window to EVERY `/api` route (default 300/60 s, env `API_RATE_LIMIT`,
  `off` disables) as a floor UNDER the per-route limiters — a request that
  passes it still hits its route's own tighter rule. Exempts only
  `/api/health` (uptime probes must never 429). Middleware rather than a
  dependency, so it runs before routing (404 probe floods spend budget too)
  and is registered inside `CORSMiddleware` (preflights never spend budget;
  a 429 still carries CORS headers). Same 429 + `Retry-After` shape as the
  per-route rules. Tests: `backend/tests/test_rate_limiting.py`.
- ~~**Registration input isn't validated**~~ **Resolved 2026-07-11**:
  `RegisterRequest` uses `EmailStr` and an 8-72 char password rule (72 =
  bcrypt truncation boundary). Login is intentionally unvalidated so accounts
  created before the rule can still sign in (`backend/schemas.py`; TD#30).
- ~~**A squatter's password survives the owner's email verification**~~
  **Resolved 2026-11-15** (account pre-hijacking, password half). Someone
  could register `victim@x` with their own password; the owner, refused with
  "already exists", requested a resend and clicked it, and `verify-email`
  flipped the account verified with the squatter's password still set. Rule
  now: an UNVERIFIED account's password is **provisional**.
  `POST /api/auth/register` on an existing unverified email replaces the
  password and full name, voids earlier links and sends a new one (under the
  per-email `RESEND_VERIFICATION_EMAIL_RATE_LIMIT` cap, since it mails an
  existing address unauthenticated); a verified email still gets the 400. The
  first Google sign-in that links an existing password account drops its
  password (unusable hash, `auth_provider='google'`, `token_version` bumped)
  whether or not it is verified, because Google proved ownership and the
  password's author may not be the owner; an unverified account is also
  marked verified.
  **Residual (accepted):** whoever re-registers LAST and gets the owner to
  click the newest link still sets the password. A squatter who re-registers
  after the owner, then gets the owner to click (the owner's own resend or
  the squatter's mail both send the newest link), ends up with a verified
  account whose password the squatter knows, until the owner resets it via
  forgot-password. Repeated re-registration can also keep voiding the
  owner's pending link (bounded by the per-IP register limit and the
  per-email cap). Because re-registration shares the per-email resend
  bucket, a squatter who fills it also makes the owner's own signup and
  resend return 429 until the window passes, while the squatter's password
  and newest link stay live; the cap is kept because dropping it would
  reopen the mail-bomb path resend-verification closes. Either forgot-password
  or the owner's first Google sign-in evicts the squatter, before or after
  verification. Tests: `backend/tests/test_email_verification.py`,
  `backend/tests/test_google_oauth.py`.

### 8.7 Claim-code onboarding attack surface (2026-08-02, feat/easy-provisioning) — considered, mitigated

`POST /api/cpo/gateways/claim` lets any authenticated cpo/admin account bind
an admin-minted gateway to their tenant given only a short code — a new
"guess a secret, get something" surface, mitigated the same way the auth
endpoints above are:
- **Keyspace:** 10 characters from a 32-symbol unambiguous alphabet
  (`23456789ABCDEFGHJKMNPQRSTUVWXYZ`) — 32^10 ≈ 1.1 × 10^15 possibilities.
- **No enumeration oracle:** an unknown code, an already-claimed code, and a
  malformed code all return the identical `404
  {"detail":"Claim code not found or already used."}` — a caller can never
  learn which case they hit (same reasoning as `forgot_password`'s generic
  200). The DB lookup always runs (even for an empty/malformed input) so the
  three cases aren't trivially distinguishable by response timing either.
- **Rate-limited:** `account_rate_limit_dependency` with
  `cpo_gateway_claim_account_rate_limiter` (default 10/60s per account,
  `CPO_GATEWAY_CLAIM_ACCOUNT_RATE_LIMIT`) bounds brute-force attempts from
  any single authenticated account — the endpoint requires auth in the first
  place (`require_role("cpo", "admin")`), so it's not open to anonymous
  scanning at all.
- **Blast radius on a successful guess:** binds one gateway's `tenant_id` to
  the guesser's own tenant — no money movement, no credential exposure (the
  MQTT broker password is never touched by this flow, see
  `deploy/docs/preflashed_unit_runbook.md`'s "Out of scope"). An operator can
  detect/undo a wrongly-claimed unit via `GET
  /api/admin/gateways/inventory` (admin-only) and re-assign it manually if
  needed — no self-service "release a claim" endpoint exists yet.
- **On the firmware side**, `GET /scan` (the captive-portal Wi-Fi network
  list) is unauthenticated but adds no exposure beyond joining the WPA2
  setup AP itself already grants (§8.1) — it's reachable exclusively via
  that AP, same as `GET /`.

Tests: `backend/tests/test_gateway_claim.py` (mint/claim/double-claim/
foreign-tenant/bad-code, mocked-DB + DB-gated), `backend/tests/test_rate_limiting.py`
(wiring).

### 8.8 Gateway-ID squatting on the manual path (2026-11-16) - **RESOLVED (admin-only)**

`POST /api/cpo/gateways` used to let any cpo account register any
not-yet-registered `gateway_id` under its own tenant. A `gateway_id` is the
device MAC, which is printed on the unit, shown in its setup portal and
broadcast on the air, so it is not a secret: a CPO could register a unit
before its real buyer and own its plugs in the backend. (It never got broker
access: the MQTT account is still created per unit by `add_gateway_user.ps1`.)
A side oracle came with it: the "already exists" 400 told any CPO whether a
given MAC was registered.

Fix: the route is now `require_role("admin")`, so a cpo gets 403 from the
role gate before the duplicate lookup runs (closing the oracle too). CPOs
onboard only through the claim-code path (§8.7), whose code is minted by an
admin with the unit and is not derivable from the MAC. In practice platform
admins have no tenant (the route still calls `_require_tenant_id`, which
400s for them), so the operator's onboarding path for any unit is the admin
inventory mint (`POST /api/admin/gateways/inventory`, admin console
Gateways page) followed by a claim. The CPO portal's "Register a gateway
manually" form is removed. Existing gateway rows, broker credentials and
the claim flow are unchanged.

Tests: `backend/tests/test_gateway_create.py` (cpo refused and admin allowed
by the route's real role dependency, claim route still open to cpo/admin),
`tools/tests/test_fake_plug.py` (simulator reuses an owned gateway, explains
mint plus claim on 403), `frontend/src/pages/cpo/CpoGateways.test.jsx`.

### 8.9 2026-11-16 batch: tenant-less scope, email case, offline cache (deployed in ac00d46)

- **Tenant-less callers (U4).** Tenant-scoped `/api/cpo/*` routes filtered with
  `tenant_id == user.tenant_id`, which compiles to `IS NULL` for a caller with
  no tenant and matched unclaimed inventory gateways, their plugs and
  platform audit rows. They now share `routers/cpo/_common.require_cpo_tenant`,
  which returns 400 "You are not associated with a tenant." before any query.
  Open without a tenant: setup, profile, firmware-releases, payout mark_paid
  and cancel. Test: `backend/tests/test_cpo_tenant_scope.py` (structural check
  that every route is guarded or allow-listed, plus a no-query assertion).
- **Email uniqueness.** Migration `0043_email_ci_unique` adds a unique index on
  `lower(email)`, so a case-variant duplicate can no longer exist and login's
  `lower(email)` lookup cannot hit `MultipleResultsFound`.
- **Offline cache (instant open).** Cache Storage holds only the public shell
  (`index.html`) and hashed `/assets`; API traffic is never cached by the
  service worker. Personal data snapshots live in localStorage, are tagged with
  the user id and a schema version, expire after 7 days, and are cleared on
  logout, logout everywhere and any 401. A snapshot is rendered dimmed and
  labelled "last saved" until fresh data replaces it.

### 8.10 2026-11-17 features wave 1 (built on `release/2026-11-17-w1`, deployed 2026-11-19)

- **Firmware log text in the UI (F4).** Forwarded firmware log text is
  untrusted device output: the diagnostics UI renders it as React text only
  (never HTML) and strips ANSI escapes. Firmware forwards only E/W lines
  (`log_forward_vprintf` in `firmware/main/main.c`), so I-level lines,
  including the `SETUP CODE` line (`ESP_LOGI`, `main.c:565`), never reach the
  server.
- **Admin health (F5).** `GET /api/admin/health` exposes host memory, disk and
  DB size to platform admins only (`require_role("admin")`); it is never added
  to the public `/api/health`.
- **Public status (F11).** `GET /api/status` is public and exposes only data
  already public via `/api/plugs/public` plus aggregate gateway counts (only
  gateways hosting public, mappable plugs) and a minute-coarsened last-seen. No
  firmware versions, backup age, IPs or gateway ids. It is limited by
  `STATUS_RATE_LIMIT` (default 20/60 per IP) and the blanket API limiter, with
  a 60 s in-process cache so request volume does not reach the DB.
- **Power curve (F2).** `GET /api/sessions/{id}/telemetry` uses the same access
  rule as session detail (404 for non-owners).

### 8.11 2026-11-17 features wave 2 (built on `release/2026-11-17-w2`, deployed 2026-11-19)

**Read-only CPO viewer (F10).** A `cpo_viewer` is enforced fail-closed in four layers:

1. `services/auth.get_current_user` refuses any non-GET/HEAD/OPTIONS request
   with 403 `read_only_demo`, except the exact pair `POST /api/auth/logout`; a
   call with no request counts as a write.
2. `routers/cpo/_common.require_cpo_tenant` repeats the check, and admin
   routes never admit the role.
3. GETs that lazily persist reservation expiry (`/api/cpo/reservations`,
   `/api/reservations/my`, `/api/plugs/{id}/reservations`, and
   `/api/plugs/available` plus `/api/plugs/{id}` through `routers/plugs.py
   _reservation_fields_for_plugs`) skip the commit for a `cpo_viewer`;
   `GET /api/sessions/{id}/invoice` answers a viewer the missing-session 404
   before any lookup, because it issues an invoice on first call and the HTML
   prints the driver's name and email (and a 403 would confirm the id exists).
   A private-group plug read gives a viewer the route's missing-plug 404, not
   403.
4. Socket.io `subscribe_session` (raises the plug's telemetry rate over MQTT)
   is refused.

PII: `routers/cpo/_common.redact_for` masks emails (`d***@domain`), phone
numbers, IPv4 addresses, `hint=`/`claim_code_tail=` values and the hint in a
promo top-up note ("Promo code ...XXXX"), in fields and in free text such as
audit details and the event feed `detail`, for a viewer; `redact_name_for` turns driver
names into initials ("S. J.", reservations and group members); `hide_for`
returns null for plug `local_ip` and coordinates, gateway `vpn_ip` and promo
`code_hint`. Private group access codes are never returned to a viewer. On the
merged tree `GET /api/cpo/promos` (F12) also masks `created_by_email` and
`note`.
`backend/tests/test_cpo_viewer_role.py` iterates every app route, so a new
write route is covered automatically; on `release/2026-11-17-w2` it asserts
403 on 70 write routes, including the F1 (`/api/sessions/start`,
`/api/sessions/queue`), F7 (`/api/me/tokens*`) and F12 (`/api/wallet/redeem`,
`/api/cpo/promos*`) ones. Gateway log bodies (`GET /api/cpo/gateways/{id}/logs`) are replaced with a
placeholder for a viewer, because firmware WARN lines carry the home Wi-Fi SSID
and the broker URL. Still visible to a viewer by design: gateway ids (the
device MAC, also the route key; onboarding needs an admin-minted claim code),
the tenant's own seller legal name and GSTIN on invoices (printed on every
invoice a driver gets), firmware release URLs (public bucket) and names inside
CPO-written free text.

**Personal read-only API tokens (F7).**

- **Tokens and storage.** Tokens are `amph_` + `secrets.token_urlsafe(32)`.
  Only the SHA-256 hex of the full token is stored (`api_tokens.token_hash`,
  unique), plus an 11-char display prefix. The raw token is returned once by
  `POST /api/me/tokens` and is never stored or logged; neither is the
  Authorization header.
- **Read-only by construction.** Only `services/api_tokens.get_meter_user`
  accepts a token, and only `GET /api/me/meter` uses it. Every other route
  goes through `get_current_user`, which only decodes JWTs, so a token gets
  401 there. A test walks every route to assert this (still true on the merged
  tree). There is no write scope, switch or MQTT path; a Home Assistant
  start/stop would bypass the wallet hold, circuit admission and reservations
  (SAFETY.md).
- **Limits.** 5 active tokens per user (creation locks the user row). 60
  requests/min per token (`API_TOKEN_RATE_LIMIT`, in process). `last_used_at`
  is stamped at most once a minute.
- **Revocation.** Single revoke via `DELETE /api/me/tokens/{id}`. All tokens
  are revoked by log out everywhere, password reset, the Google first-link
  takeover and account closure. A disabled owner is refused at use time.
- **Revocation gaps closed.** The admin role change or disable and the legacy
  sid-less `/api/auth/logout` fallback now revoke API tokens in the same commit
  as their `token_version` bump, so disable-then-re-enable no longer resurrects
  a token. The email-verification bump does not (it is not a compromise
  signal). The meter scope is recomputed from the current role on every
  request.
- **Caching.** Responses carry `Cache-Control: no-store` (global).

**Promo code redemption (F12).**

- Codes are 16 symbols from the unambiguous 31-symbol alphabet (about 79
  bits). Only sha256(code) is stored, like password-reset tokens; the plain
  code is shown once to the issuing CPO. The stored 4-character hint leaves
  about 59 bits unknown.
- Redeem is limited per IP (`PROMO_REDEEM_RATE_LIMIT`, default 20/3600) and
  per account (`PROMO_REDEEM_ACCOUNT_RATE_LIMIT`, default 10/3600).
- It returns one generic 404 for every invalid case, so it is not an
  exists-versus-expired oracle. The 409 "issuer pool exhausted" is reached
  only by a valid, redeemable code.
- Redemption locks Tenant, then PromoCode, then User (same order as
  `POST /api/cpo/topups`), and re-checks all limits under the lock.
- DRIVER role only, so a CPO cannot redeem their own codes.

**Charge-complete auto-stop (F1).** No security change; it only switches a
relay OFF (SAFETY.md).

**OCPP bridge (`tools/ocpp_bridge`).** Runs on a laptop, not the VM. It holds
one read-only `amph_` token (env `AMPHIVE_METER_TOKEN`), so it can only read
`GET /api/me/meter`, and it refuses every command a CSMS sends. Keep the token
out of shell history and revoke it from Account when done.

### 8.12 2026-11-19 features wave 3 (built on `release/2026-11-17-w3`, deployed 2026-11-19)

**Read-only viewer (F10) on the merged tree.** The every-write-route walk
(`backend/tests/test_cpo_viewer_role.py`) asserts 403 `read_only_demo` on 74
write routes, including the new `PUT /api/me/notification-prefs` (C7),
`POST/PATCH/DELETE /api/me/routines*` (C5) and the changed
`PUT /api/cpo/plugs/{id}`, `PATCH /api/sessions/{id}/limits` and
`POST /api/reservations` (C4), pinned by
`test_wave3_write_routes_are_in_the_viewer_walk`. New GETs a viewer can reach:

- **Gateway selftest (C10).** `GET /api/cpo/gateways/{id}/selftest` is
  viewer-safe by construction: it returns no IP, SSID, broker URL or log
  text, only pass/warn/fail with generic hints and plug names. `label`,
  `detail` and `fix_hint` also pass through `redact_for` for a `cpo_viewer`
  (the label carries the plug name, which is operator free text).
- **Plug hours (C4).** `plugs.access_note` is operator free text: masked with
  `redact_for` for a `cpo_viewer` on `GET /api/cpo/plugs` and on the driver
  routes `/api/plugs/available` and `/api/plugs/{id}`. It is never included
  in the unauthenticated `/api/plugs/public`, and it is rendered as a React
  text node, never as HTML. Amenity tags come from a fixed server-side
  allowlist; opening hours and `max_session_minutes` are not personal data.
- **Estimate (C3).** `GET /api/plugs/{id}/estimate` is read-only and returns
  only numbers and timestamps (no personal or infra data), so it needs no
  masking; plug visibility reuses `ensure_plug_group_access` (a viewer gets
  the missing-plug 404, like `GET /api/plugs/{id}`).
- **Own-account reads (C7, C5).** `GET /api/me/notification-prefs` returns
  only the caller's own toggles, times and timezone name, and
  `GET /api/me/routines` only the caller's own routines (another driver's
  routine answers 404), so no viewer masking applies.

**Notification preferences (C7).** Prefs can mute only routine pushes.
Safety, fault and billing notices (severity critical or warning, plus
`ALWAYS_PUSH_TYPES` in `services/notification_prefs.py`, which includes
`routine_started`, `routine_disabled` and `queued_charge_started`, so every
unattended relay energization, routine or one-off scheduled or outage-queue,
pushes once) are decided before any prefs read
and always push, even in quiet hours; a test pins that no allowlisted type can
be given a toggle. A prefs read failure fails open (push sent). The feed row
is never suppressed.

Wave 4 added toggles only for informational types (`rate_changed`,
`plug_available`, `reservation_booked`, `reservation_started`, `queued`).
Booking changes made against the driver (`reservation_cancelled`,
`reservation_ahead`) are severity warning and have no toggle, and
`test_allowlist_names_the_safety_billing_and_routine_types` still asserts the
allowlist and the toggles are disjoint.

**Charge routines (C5).** Owner-only routes; another driver's routine is a 404
(no existence oracle). A routine re-checks private-group access at every
occurrence and never queues for a disabled or closed account. The materialize
pass locks the routine row and then the plug row FOR UPDATE, so its check for
another driver's WAITING row is serialized with the queue endpoint's
scheduled path. Safety posture: SAFETY.md.

### 8.13 2026-11-19 wave 4 R1 fixes (built on `release/2026-11-19-r1`, deployed 2026-11-20)

**Data rights.** Account closure additionally deletes the user's `plug_reviews`
and `plug_photos` and clears `users.notification_prefs`. Closure deletes the
stored photo objects in a background task after the response; rejected photos
are skipped because their object is deleted at rejection. A deletion that fails
is logged and the object is left as an unreachable orphan (its row is gone, so
it is never served). `promo_redemptions` are retained against the tombstone
(usage count, linked to an offline top-up). The export now also lists charge
routines, promo redemptions, the user's plug reviews and photos, queued charges
and capacity requests; it never contains a promo code hash or hint, an API token
digest, or a photo object name or bucket URI.

**Review authors.** Public reviews never display anything derived from an
email: `author_display` is the first word of a real `full_name`, else "AmpHive
driver", and a Google signup without a name claim stores an empty `full_name`.
Known limit: existing accounts whose `full_name` is an email local part (earlier
Google signups) are not rewritten (no migration); the review rule hides it, but
CPO screens (initials for a viewer) and the invoice Bill To still show it.

**cpo_viewer.** `GET /api/sessions/{id}/invoice` gives a viewer an existing
invoice of its own tenant only, and never issues one (issuing assigns the next
invoice number, a write). The HTML Bill To name goes through `redact_name_for`
(initials) and the email through `redact_for`; the JSON carries no name or email
(it has `driver_user_id`, an integer, as `GET /api/cpo/invoices` already gives
viewers). A missing session, another tenant's session and a session with no
issued invoice all answer the same 404, so there is no existence oracle.
Pending and rejected plug photos stay hidden from a viewer (image 404, and the
CPO photo list returns approved photos only). The every-write-route walk on the
merged tree asserts 403 `read_only_demo` on 74 write routes.

### 8.14 2026-11-19 wave 4 R2 features (built on `release/2026-11-19-r2`, deployed 2026-11-20)

Stacked on R1; migrations `0051` to `0056`. The full per-lane behaviour is in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) section 0h. This section is the security view.

**Group invites (C9).** The invite token is 256-bit (`secrets.token_urlsafe(32)`), stored only as a SHA-256 digest (`group_invites.token_hash`, UNIQUE), single-use (a conditional UPDATE consumes it) and expires after 7 days. Accepting needs a signed-in account whose verified email equals the invite email (case-insensitive); a different email or an unverified account is refused (403) without consuming the invite and without revealing the invited address. Creating an invite does no user lookup, so there is no account-enumeration oracle. Sends are capped per CPO user (`GROUP_INVITES_PER_DAY`, 20) and platform-wide (`GROUP_INVITES_GLOBAL_PER_DAY`, 50) to protect the mail server's reputation, and only a tenant that owns at least one claimed hardware gateway may send (becoming a CPO is self-serve, owning hardware is not; the Gateway row behind an OCPP charge point, which a CPO can mint itself while `OCPP_CSMS_ENABLED` is on, does not count). Invite addresses must match the viewer masker's pattern (ASCII local part, alphabetic TLD of 2+ letters), so `mask_pii` always masks them fully for a `cpo_viewer`; the group name is flattened and capped before it is mailed and never appears in the Subject line; the `group.invite` audit detail carries no address. Invite mail is not silenced by `BILLING_EMAILS`. Residuals: the caps are check-then-insert and per CPO user (two concurrent sends can overshoot by one; a tenant with several CPO users gets the cap per user); deleting a group cascades its invite rows and resets both counts (only a tenant that owns a gateway can use this); addresses outside the masker's character class cannot be invited by email (the access code still works).

**Per-member price override (C9).** Only the owning tenant's CPO can set it (tenant-scoped group lookup, 404 across tenants), private groups only, and it applies only to that member on that group's plugs. It is frozen on the session at start (`member_price_override`), so a later tariff edit or revoke cannot reprice or stop a running session; the hold is sized at the override, so a low override cannot under-reserve. A flat price is never negative (`0 < x <= 1000`; a sub-cent value rounds to 0.00, a known nit shared with the tariff schema).

**Idle fee (C1) and no-show fee (C8): money movements.** Both are driver ledger debits that can only shrink toward the driver's side:

- *Idle fee* is settled once inside `finalize_charging_session`, under the user and session row locks that already serialize finalize; an existence check on the `idle_fee` ledger line guards a second write. It is capped by the terms copied onto the session at start (a tariff edit cannot raise a running session's fee), by the session's own hold minus the energy debit, and by the wallet (`debit_wallet_clamped`), so it can never overdraw or exceed the reservation. Idle time comes only from live telemetry and closes at the earlier of the plug's last live frame and the session's last frame, so a gateway outage or a reaper stop is never billed as idle. It is part of `coins_spent`, so the dispute route can refund it. Sessions that opted into auto-stop when full never pay it.
- *No-show fee* is charged only by the reaper sweep, never by a request, once per reservation (UNIQUE `ledger_transactions.reservation_id`), at most the available balance, never negative, capped server-side by `RESERVATION_NO_SHOW_FEE_MAX_COINS`, snapshotted at booking (a later plug edit cannot raise it), and skipped on any signal that the plug or gateway may have been offline, in maintenance, closed, or in use (the safe direction), and when the holder could not have started (account disabled or closed, or no longer a member of the plug's private group). Cancelling inside the grace window avoids it. It has no session, so the dispute route cannot refund it: a wrong fee is returned by an admin balance adjustment after the driver contacts support (`/refunds` section 4).

**Reservation approval authorization (C8).** `approve` and `decline` are tenant-scoped (`require_cpo_tenant` plus a `tenant_id` filter, 404 across tenants) and serialized on the plug row lock then the reservation row, the same order as booking, cancel and session start. A `cpo_viewer` gets 403 on both. A `pending` reservation never authorizes or blocks a start. Approval re-checks the plug's current opening hours (409 when closed), refuses a plug in `MAINTENANCE`, and refuses a requester who has since lost access to the plug's private group (409, the request stays `pending`). The `reservation_needs_approval` bell goes to the tenant's own CPOs only.

**OCPP 1.6J central system (C2): a new WebSocket ingress, flag-gated, OFF by default and OFF in production.** `/ocpp/{charge_point_id}` is mounted only when `OCPP_CSMS_ENABLED` is set; no proxy route reaches it (Caddy and nginx are unchanged). With the flag off neither `routers/ocpp.py` nor `services/ocpp_adapter.py` is imported (pinned by `test_ocpp_csms.py`), so there is no new attack surface in production. Controls when it is on:

- Subprotocol `ocpp1.6` required. OCPP security profile 1: HTTP Basic, the username must equal the path id. The password is generated server-side, returned once at registration and stored only as a bcrypt hash; the check runs in a worker thread and an unknown id pays the same bcrypt cost against a dummy hash (no timing oracle for registered ids).
- Limits: a per-IP handshake limit (every handshake counts), a global connection cap, one connection per charge point, text frames only, a per-frame size cap, a per-connection message rate limit and an idle timeout (close codes 1003, 1008, 1009).
- Pydantic payload models with OCPP length limits and capped list sizes; a validation error is never echoed back (it would embed the idTag).
- Tenant scoping on every message: connectors resolve only to plugs of the charge point's own backing gateway, and transactions only to its own `ocpp_transactions` rows, so a charge point cannot meter or stop another's session (pinned by `test_ocpp_csms_db.py`).
- idTags are per operator (`ocpp_id_tags` is unique on `(tenant_id, tag_hash)`): a charge point answers `Invalid` for any tag not enabled for its own tenant, so an operator that once read a card cannot open a billed session against the driver's balance and cannot use Authorize as a cross-tenant oracle. Only a SHA-256 digest is stored (a tag is not a secret, the card broadcasts it, so the digest is a lookup key and not a password hash). A closed or disabled account is refused at Authorize and StartTransaction.
- Metered energy is bounded by `OCPP_MAX_CONNECTOR_KW` (default 50) times the time since the server-side session start (plus 0.1 kWh); a backwards register is ignored.
- Nothing logs a password, an Authorization header, a clear idTag or a raw frame.
- No actuation: the central system never sends a CALL and never switches anything. The shared backend stop paths still publish their usual MQTT OFF to the backing gateway's `amphive/gateways/ocpp-<id>/...` topic, but nothing subscribes there and no broker credentials exist for `ocpp-*` ids, so those publishes are inert. See [SAFETY.md](../SAFETY.md).
- There is no GET route that returns charge point data, so a `cpo_viewer` sees nothing new; the three HTTP write routes are 403 for a viewer (pinned by mounting the router alone in `test_cpo_viewer_role.py`).

Accepted residuals: profile 1 sends the password on every handshake, so TLS at the proxy is mandatory if the module is ever enabled (and a proxy route plus a matching uvicorn `--ws-max-size` are then needed; the size check runs after uvicorn buffers the frame, 16 MiB by default); `POST /api/ocpp/id-tags` answers 409 for a tag already bound at that operator (it reveals the binding only to someone who already holds the tag value) and 404 for an unknown charge point id (ids are printed on the charger, not secret); the module is validated only against a simulator, and its connected-charger keep-alive writes one UPDATE per 30 s per charge point.

**Viewer masking of the new reads (F10).** Every non-GET route stays behind the global 403 `read_only_demo` guard; the route walk now also pins `PUT /api/me/vehicle`, `POST /api/sessions/queue/ready-by`, the member price route, group invite create, revoke and accept, reservation approve and decline, `PUT /api/cpo/plugs/{id}` and the tariff writes (the OCPP writes are pinned separately). New GETs: `GET /api/cpo/groups/{id}/invites` masks the invitee email for a `cpo_viewer` (always fully, by the invite address rule above); the CPO reservation list shows `pending` and `declined` rows through the same `redact_for` / `redact_name_for` masking of the driver email and name as before; `GET /api/cpo/plugs` and the tariff reads add only operator configuration (reservation mode, fee, idle terms), no personal data. `GET /api/me/vehicle` returns only the caller's own figures (a viewer may read their own).

**Export and closure coverage of the new user tables.** `ocpp_id_tags` is in the data export (id, operator tenant, created_at; never a tag, only a digest exists) and hard-deleted on account closure. `group_invites` is operator-side: it is not in the user's export (the membership itself is exported under `group_memberships`), and on closure every invite the account accepted, or that was sent to its address, keeps its row (the send caps count it) with `email` rewritten to the tombstone address and a still-pending one revoked, in the same commit, so nothing links the tombstone back to the person. Outside closure the invite row keeps the invitee address as typed (lowercased) after it is accepted or revoked, and until the group is deleted (which cascades the row); only the closure scrub rewrites it. Closure also cancels `pending` reservations (not only `booked`). The new `users` columns from 0053 are covered too (fixed in the cross review): the export's `account` block carries `vehicle_profile`, `monthly_insights_email` and `insights_email_month`, and closure resets all four (`vehicle_profile` NULL, the opt-in false, the month NULL, the failure count 0); the monthly email pass also skips closed (`deleted_at`) and disabled accounts. Each exported `group_memberships` entry carries the C9 `price_per_kwh_override`. Tables are classified in `_USER_TABLES` and every `users` column in `_USER_COLUMNS` (`test_account_closure.py`), so a new personal column cannot slip past the export and closure.

**Monthly insights email (F8V).** Opt-in (default off), sent only to the account's own address, no free text other than the escaped full name, never a notification (no push preference or quiet hour mutes it or is muted by it), claim-first so a retry or a second pass cannot duplicate it, and it touches no plug. It does not honour `BILLING_EMAILS` (a separate opt-in).

**Durable notice state (DUR).** Not a new surface: the once-per-session notice claims and the gateway offline state move from process memory to the `charging_sessions` and `gateways` rows (claim-before-notify, so a crash can lose one notice but never repeat it). A DB error on a claim fails open and sends the notice.

---

## Quick remediation checklist

Status — open items and recently closed:
- [x] **Web HTTPS front door deployed + verified in prod** (2026-07-11):
      Caddy on 80/443, validated Let's Encrypt cert, http→https redirect.
      See §3 and `deploy/docs/web_tls_rollout.md`.
- [x] ~~Drop tcp:8000 from `allow-amphive-ports`; add HSTS~~ **Done
      2026-07-11** (`allow-amphive-ports` is tcp:80-only now; HSTS
      max-age=31536000 in the generated Caddyfile).
- [x] Replace DuckDNS with a real domain (2026-07-20) — `amphive.app` /
      `cpo.amphive.app` are live; DuckDNS retired. Bare-IP serve-mode is
      DELIBERATELY kept (not flipped to a redirect) — it is the DNS-outage
      escape hatch; see the TODO.md cutover entry's DECISION note.
- [x] **Rotate** WireGuard keys, DuckDNS token, Tapo & DB passwords at the source
      (2026-07-06). Dead old values remain in git history — *optional* scrub.
- [x] **Commit + deploy** the CORS allowlist (2026-07-06) — live in prod.
- [x] Add MQTT broker **auth** (2026-07-07) — `allow_anonymous false` + passwd
      file; backend, healthcheck, and gateway firmware (NVS creds) all
      authenticate; per-gateway accounts + topic ACLs + TLS on public 8883 as
      of 2026-07-10 (see §3, §8.3).
- [x] Set a strong `JWT_SECRET_KEY` in every environment — deploy.ps1 aborts on
      a missing/short/default secret (2026-07-05) and prod deploys since prove a
      strong key is set; the backend falls back to an ephemeral key elsewhere.
- [x] MQTT bound to the overlay IP + public 1883 firewall rule dropped (2026-07-06).
- [x] CORS restricted to an allowlist in `backend/main.py` (2026-07-06, deployed).
- [x] MQTT broker **TLS** rollout completion (2026-07-20): all gateways on
      direct-MQTT/8883; plaintext 1883 no longer host-published (see §3).
- [x] DB-level non-negative-balance CHECK (2026-07-07) — Alembic
      `0002_wallet_non_negative` adds `ck_users_coin_balance_non_negative`
      (see §5).
- [x] Unique `razorpay_payment_id` ledger column (2026-07-06) —
      `uq_ledger_razorpay_payment_id` + `IntegrityError` handling in
      `_credit_topup` closes the concurrent /verify + webhook double-credit race.

Device security (2026-07-06 audit, statuses as of 2026-07-11 — see
[§8](#8-firmware--gateway-device-security--backend-follow-up-gaps-2026-07-06-audit)):
- [x] ~~Lock down the provisioning portal~~ **Resolved fw 1.6.0** — WPA2 setup
      AP + per-device setup code gating `/save` + 10-min idle timeout +
      AP-only interface (§8.1).
- [ ] **Enable flash encryption + Secure Boot v2** so NVS secrets (Tapo account,
      MQTT credentials, setup code) aren't extractable (§8.2, HIGH).
- [x] ~~Ephemeral/tagged overlay keys + broker auth/ACL/TLS~~ **Resolved
      2026-07-10** — devices left the overlay; per-gateway broker credentials +
      topic ACLs + TLS are live (§8.3).
- [ ] **Require a button-hold for provisioning** instead of auto-opening the
      portal on Wi-Fi loss (§8.4 — now LOW: the portal is locked + idle-times-out
      since fw 1.6.0).
- [x] **Validate `plug.gateway_id` against the topic gateway** before billing
      telemetry (2026-07-11; §3, §8.5) — plus guarded ingestion casts (TD#25)
      and registration validation (TD#30) in the same change.
- [x] ~~Consume `+/alarms`~~ **Resolved 2026-07-10** — alarms persist as
      `gateway_events` + CPO events feed (§3, TD#21).
- [x] ~~Auth rate limiting on login/register~~ **Resolved 2026-07-11** —
      per-IP sliding window, 429 + Retry-After (§8.6); JWT revocation itself
      shipped 2026-07-08 (§2).

Done (2026-07-05):
- [x] Remove committed secrets from tracked files; add `.example` / env-var paths
      (`tools/*` committed `3e20dbd`, `setup_duckdns.sh`, `amphive_tunnel.conf`,
      `wireguard_tunnel_setup.md`).
- [x] Rotate the Tapo account password.
- [x] Server-authoritative payment amounts in `/api/payments/verify`.
- [x] Refuse known-default JWT secrets (backend + deploy gate).

Done (2026-07-02):
- [x] Implement role checks for CPO/admin actions (`require_role`).
- [x] Remove/authenticate `gateways/register` / `plugs/register`.
- [x] Make wallet credit/debit atomic (row lock).
- [x] Pass JWT token to SSE live telemetry connection to authenticate users.
