"""
AmpHive SQLAlchemy ORM Models
==============================
Defines all database models using SQLAlchemy 2.0 mapped_column syntax.
Covers: Tenants, Users, Gateways, Plugs, ChargingSessions, LedgerTransactions,
ChargerGroups, and GroupMemberships.

Phase 2 additions (marked with [P2]):
- ChargerGroup: public vs private (access-code-gated) plug groups
- GroupMembership: many-to-many join table for user <-> private group access
- Plug.group_id: links each plug to a charger group
"""

import enum
from datetime import date, datetime, time
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass

# --- Python Enums corresponding to DB Custom Types ---

class UserRole(str, enum.Enum):
    ADMIN = "admin"
    CPO = "cpo"
    DRIVER = "driver"
    # [F10] Read-only CPO demo login: sees its tenant's CPO console, cannot
    # change anything. Every non-GET/HEAD/OPTIONS request is refused in
    # services/auth.py (enforce_viewer_read_only). Added via ALTER TYPE in
    # migration 0045_cpo_viewer_role.
    CPO_VIEWER = "cpo_viewer"

class GatewayStatus(str, enum.Enum):
    ONLINE = "online"
    OFFLINE = "offline"

class PlugStatus(str, enum.Enum):
    AVAILABLE = "available"
    OCCUPIED = "occupied"
    OFFLINE = "offline"
    MAINTENANCE = "maintenance"

class SessionStatus(str, enum.Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    PAID = "paid"
    CANCELLED = "cancelled"

class TransactionType(str, enum.Enum):
    TOPUP = "topup"
    SESSION_DEBIT = "session_debit"
    REFUND = "refund"
    # [Offline top-ups] A CPO manually credited this driver's wallet for cash
    # collected offline (see OfflineTopup below + routers/cpo/_topups.py).
    # Added via ALTER TYPE in migration 0026_offline_topups — the first
    # migration in this repo to extend a native Postgres enum rather than
    # create one.
    CPO_TOPUP = "cpo_topup"
    # [Account closure] Remaining charging credit forfeited when a user closes
    # their account. Credit is a closed-loop, non-withdrawable instrument
    # (see the /terms page), so closure zeroes it — recorded as its own ledger
    # line rather than a silent write so the running balance still reconciles.
    # Added via ALTER TYPE in migration 0038_account_closure (same pattern as
    # 0026_offline_topups).
    ACCOUNT_CLOSURE = "account_closure"
    # [Idle fee C1] The capped per-minute fee for a car left plugged in after
    # it looked fully charged, settled once at finalize as its own line
    # (services/idle_fee.py). Added via ALTER TYPE in migration 0052_idle_fee.
    IDLE_FEE = "idle_fee"
    # [C8] A capped no-show fee for a confirmed reservation the holder never
    # used, charged only by the reaper sweep
    # (services/reservations.py reap_reservation_no_shows_once), at most the
    # driver's available balance. Added via ALTER TYPE in migration
    # 0055_reservation_approval.
    RESERVATION_NO_SHOW_FEE = "reservation_no_show_fee"

# --- SQLAlchemy Model Classes ---

class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [Tariffs] The tenant-wide fallback tariff, used by services/pricing.py's
    # resolve_rate_for_plug() when a plug has no tariff of its own and (if
    # grouped) its charger group has none either. NULL = no tenant default
    # configured yet -> resolution falls through to the global COINS_PER_KWH
    # env var. ON DELETE SET NULL: deleting the referenced Tariff must not
    # break the tenant row, just drop back a link in the resolution chain.
    # use_alter breaks the tariffs<->tenants FK cycle for DDL sorting (tariffs
    # already references tenants via tariffs.tenant_id): the back-reference is
    # added via ALTER after both tables exist, otherwise create_all/drop_all
    # (the DB-gated test fixtures) raise CircularDependencyError. Named to match
    # the auto-generated name from the migration's inline REFERENCES clause.
    default_tariff_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("tariffs.id", ondelete="SET NULL", use_alter=True,
                   name="tenants_default_tariff_id_fkey"),
        nullable=True,
    )
    # [GST Invoices] Optional GST registration identity for this tenant
    # (CPO) — rendered as the invoice "seller" block and SNAPSHOTTED onto
    # every Invoice at issue time (services/invoices.py
    # issue_invoice_for_session), so a later edit here never rewrites an
    # already-issued invoice. NULL/blank is legal: a CPO not yet
    # GST-registered can still issue an invoice (the GSTIN line just prints
    # blank) — deliberately not NOT NULL, since retrofitting GST config onto
    # existing tenants is an operational rollout step, not a schema
    # requirement.
    gstin: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    legal_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    # Prefix for this tenant's invoice numbers (e.g. "ACME"); NULL falls
    # back to a tenant-scoped default ("INV<tenant_id>") at issue time, not
    # a bare "INV" — invoice_number is globally unique, so two different
    # unconfigured tenants must not collide on the same fallback (see
    # services/invoices.py issue_invoice_for_session).
    invoice_prefix: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    # The next sequential invoice number to allocate for this tenant.
    # Incremented under a `SELECT ... FOR UPDATE` on this row at issue time
    # so two concurrent issues for this tenant never mint the same
    # invoice_number — read/updated as plain columns (not a mapped-entity
    # mutation) the same way services/wallet.py's debit_wallet_clamped
    # bypasses the identity map; see that module's docstring for why.
    next_invoice_seq: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"), nullable=False)
    # [Pricing v2 — docs/PRICING_V2_SPEC.md] IANA timezone this CPO's
    # minute-of-day tariff slots (TariffSlot.start_min/end_min) are interpreted
    # in: a slot is a CPO-local WALL-CLOCK window, so resolving which slot
    # covers "now" must first project the instant into this zone
    # (services/pricing.py resolve_rate_window). NOT NULL with a server_default
    # so every existing row backfills to India's zone at migration time; a
    # bad/blank value falls back to "Asia/Kolkata" (then UTC) at resolve time.
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata", server_default=text("'Asia/Kolkata'"))
    # [Queued charge] Tenant-level defaults for the queue-charge-during-outage
    # feature (docs/proposals/queued-charge-offline-plug.md). Per-plug overrides
    # live on Plug (NULL = inherit these); resolved by services/session_start.py
    # queued_charging_enabled()/auto_start_delay()/queue_ttl(). Mirrors the
    # Tenant-default + Plug-override precedent of tariffs and current caps.
    #   - queued_charging_enabled: gate the feature per CPO (off by default).
    #   - auto_start_delay_min: continuous-power debounce (minutes) before the
    #     reaper auto-starts a queued charge — a brief line-test blip never
    #     energizes the plug.
    #   - queue_ttl_min: how long a WAITING queued charge lives before it
    #     EXPIRES (default 12 h) rather than lingering forever.
    queued_charging_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    auto_start_delay_min: Mapped[int] = mapped_column(Integer, default=2, server_default=text("2"), nullable=False)
    queue_ttl_min: Mapped[int] = mapped_column(Integer, default=720, server_default=text("720"), nullable=False)

    # Relationships
    users: Mapped[List["User"]] = relationship("User", back_populates="tenant", cascade="all, delete-orphan")
    gateways: Mapped[List["Gateway"]] = relationship("Gateway", back_populates="tenant", cascade="all, delete-orphan")
    sessions: Mapped[List["ChargingSession"]] = relationship("ChargingSession", back_populates="tenant", cascade="all, delete-orphan")
    # [P2] A tenant (CPO) can own multiple charger groups
    charger_groups: Mapped[List["ChargerGroup"]] = relationship("ChargerGroup", back_populates="tenant", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    # DB-level backstop for the wallet: application code already row-locks and
    # clamps debits to the available balance, but only this constraint makes a
    # negative balance impossible through any write path. Added in migration
    # 0002 (which also clamps pre-existing negative rows to 0).
    __table_args__ = (
        CheckConstraint("coin_balance >= 0", name="ck_users_coin_balance_non_negative"),
        # [Google OAuth] A Google identity ("sub" claim) can back at most one
        # AmpHive account — partial unique index so the many NULLs (accounts
        # that never linked Google) don't collide with each other. Mirrors
        # the session_disputes "one open dispute" partial-unique pattern.
        # Alembic revision 0033_google_identity.
        Index(
            "uq_users_google_sub",
            "google_sub",
            unique=True,
            postgresql_where=text("google_sub IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    role: Mapped[UserRole] = mapped_column(SQLEnum(UserRole, name="user_role", values_callable=lambda x: [e.value for e in x]), default=UserRole.DRIVER, nullable=False)
    # Money: NUMERIC(12,2) → Decimal in Python. All wallet math goes through
    # services.money.to_money to avoid float rounding drift. See models money note.
    coin_balance: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    # Monotonic token epoch: embedded in every JWT as the `tv` claim and
    # re-checked on each request. Bumping it (log out everywhere, password
    # change, admin revoke, closure) invalidates all previously issued tokens
    # for this user on every device. Per-device logout instead revokes one
    # sign-in session id (see RevokedSession). Added in migration 0003.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    # [Admin] Platform-admin kill switch for an account: login refuses a
    # disabled user (403 "account_disabled") and get_current_user rejects
    # them the same way, so existing tokens die immediately (the admin PATCH
    # that sets this also bumps token_version as a belt-and-braces revoke).
    # Soft lock, not a delete — balance/ledger/session history stay intact.
    # Alembic revision 0025_user_disable.
    is_disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    # [Email verification] Whether this account has proven ownership of its
    # email address. New password signups start False (register no longer
    # auto-logs-in — it emails a single-use EmailVerificationToken; login 403s
    # until this flips true). Google signups/links set it True (Google asserts
    # the verified email). Every row predating this feature was GRANDFATHERED to
    # true by migration 0037 so the live user base is never locked out. Closes
    # the account-PRE-hijacking class at its root (an unverified email can no
    # longer hold a usable credential). Alembic revision 0037_email_verification.
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    # [Google OAuth] Which identity provider created this account: 'password'
    # (default — every pre-existing row backfills here) or 'google'. Purely
    # informational — it does NOT gate password login by itself: a
    # Google-only account's hashed_password is an unusable random hash (see
    # services/auth._DUMMY_PASSWORD_HASH for the same "unusable hash" trick),
    # so password login already refuses it with zero changes to that route.
    # Alembic revision 0033_google_identity.
    auth_provider: Mapped[str] = mapped_column(String(20), default="password", server_default=text("'password'"), nullable=False)
    # The stable Google account identifier (the verified ID token's "sub"
    # claim) once this account has signed in with Google at least once —
    # either created via Google (auth_provider='google') or a
    # password-created account that later linked one (auth_provider stays
    # 'password': linking adds a second sign-in method, it doesn't rewrite
    # how the account originated). NULL = never linked. See the partial
    # unique index above. Alembic revision 0033_google_identity.
    google_sub: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # [Account closure] When the account holder closed this account. NULL for a
    # live account. The row is kept as an anonymised TOMBSTONE rather than
    # deleted: every user_id FK is ON DELETE CASCADE, so a real DELETE would
    # take the account's charging sessions, ledger transactions and GST tax
    # invoices with it — records the operator must keep and that feed the CPO's
    # earnings and payout watermark. See services/account_closure.py.
    # Alembic revision 0038_account_closure.
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [Notification prefs] Per-type push toggles and quiet hours, the JSON dump
    # of services/notification_prefs.NotificationPrefs. NULL = defaults (all on,
    # no quiet hours). Gates Web Push only, never the in-app feed row.
    # Alembic revision 0048_notification_prefs.
    notification_prefs: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # [F8V] The driver's own insights assumptions (km per kWh, petrol price and
    # petrol km per litre), the JSON dump of services/insights.VehicleProfile.
    # NULL = every default. The monthly insights email is opt-in (default off);
    # insights_email_month is the last "YYYY-MM" decided (claimed, sent or
    # skipped as empty) and insights_email_failures counts send failures for the
    # pending month. Alembic revision 0053_vehicle_profile.
    vehicle_profile: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    monthly_insights_email: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    insights_email_month: Mapped[Optional[str]] = mapped_column(String(7), nullable=True)
    insights_email_failures: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"), nullable=False)

    # Relationships
    tenant: Mapped[Optional[Tenant]] = relationship("Tenant", back_populates="users")
    sessions: Mapped[List["ChargingSession"]] = relationship("ChargingSession", back_populates="user", cascade="all, delete-orphan")
    transactions: Mapped[List["LedgerTransaction"]] = relationship("LedgerTransaction", back_populates="user", cascade="all, delete-orphan")
    # [P2] Groups the user has joined (via access codes)
    group_memberships: Mapped[List["GroupMembership"]] = relationship("GroupMembership", back_populates="user", cascade="all, delete-orphan")


# Every lookup is func.lower(User.email) == normalize_email(...), so a
# case-variant duplicate (which the byte-exact unique on `email` allows) would
# make login raise MultipleResultsFound. This expression unique index closes
# that at the DB. Alembic revision 0043_email_ci_unique. Declared after the
# class so it can reference the mapped column (an expression index cannot be
# written in __table_args__ without a Column object).
Index("uq_users_email_lower", func.lower(User.email), unique=True)


class Gateway(Base):
    __tablename__ = "gateways"

    # [Claim-code onboarding] A partial-unique index (mirrors
    # uq_users_google_sub): only inventory-minted rows carry a claim_code, so
    # the many NULLs (gateways created the old hand-registered way) never
    # collide with each other. Alembic revision 0034_gateway_claim_code.
    __table_args__ = (
        Index(
            "uq_gateways_claim_code",
            "claim_code",
            unique=True,
            postgresql_where=text("claim_code IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True) # MAC address or hardware UUID
    # [Claim-code onboarding] NULL = unclaimed inventory (admin-minted,
    # awaiting a CPO to claim it via POST /api/cpo/gateways/claim). Mirrors
    # the User.tenant_id nullable-FK precedent above. ondelete="CASCADE" only
    # ever fires for a non-NULL value, so an unclaimed row is unaffected by
    # any tenant delete. Alembic revision 0034_gateway_claim_code.
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    vpn_ip: Mapped[str] = mapped_column(String(45), unique=True, nullable=False)
    status: Mapped[GatewayStatus] = mapped_column(SQLEnum(GatewayStatus, name="gateway_status", values_callable=lambda x: [e.value for e in x]), default=GatewayStatus.OFFLINE, nullable=False)
    # Firmware version last reported in the gateway's `online` status payload
    # (e.g. "1.5.0-direct"). NULL until the gateway first connects and reports
    # it. Lets a CPO see which gateways need an OTA.
    firmware_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # [Claim-code onboarding] A short, unambiguous-alphabet code an admin
    # mints alongside an unclaimed inventory row (POST
    # /api/admin/gateways/inventory) and prints on the unit/box label. NULL
    # for gateways created the old way (direct CPO registration). Not
    # cleared on claim — kept for admin audit/reprint; claimed-or-not is
    # `claimed_at IS NOT NULL`, not code presence. See the partial unique
    # index in __table_args__.
    claim_code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # [Claim-code onboarding] Set once, when POST /api/cpo/gateways/claim
    # successfully binds this row to a tenant. NULL = never claimed (either
    # unclaimed inventory, or a legacy row with no claim_code at all).
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Liveness marker: written ONLY by the MQTT handlers (status connect/LWT +
    # throttled telemetry refresh) and read by the session-start liveness gate.
    # No onupdate hook — an unrelated row edit (e.g. a CPO rename) must not
    # make a dead gateway look freshly seen.
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [Operator alerts F3] Durable alert state (services/operator_alerts.py),
    # written only on an alert decision under this row's lock, never per frame.
    # offline_notified_at: a "Gateway offline" alert is outstanding (cleared by
    # the "back online" follow-up). last_operator_alert_at: when the last
    # offline alert went out (cooldown; a pending "still offline" re-check is
    # re-armed from it at startup). Alembic revision 0051_durable_notice_state.
    offline_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_operator_alert_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    tenant: Mapped[Optional[Tenant]] = relationship("Tenant", back_populates="gateways")
    plugs: Mapped[List["Plug"]] = relationship("Plug", back_populates="gateway", cascade="all, delete-orphan")


class Plug(Base):
    __tablename__ = "plugs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gateway_id: Mapped[str] = mapped_column(String(50), ForeignKey("gateways.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    local_ip: Mapped[str] = mapped_column(String(45), nullable=False) # VLAN 20 IP
    plug_model: Mapped[str] = mapped_column(String(50), default="tapo_p110", nullable=False)
    # Stable device identity reported by the AmpHive Agent's discovery
    # (brand-scoped, e.g. "kasa:AA:BB:CC:DD:EE:FF"). NULL for ESP-gateway or
    # manually-provisioned plugs. Used to auto-populate + reconcile agent-
    # discovered plugs idempotently (the agent then adopts the assigned id).
    unique_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    status: Mapped[PlugStatus] = mapped_column(SQLEnum(PlugStatus, name="plug_status", values_callable=lambda x: [e.value for e in x]), default=PlugStatus.OFFLINE, nullable=False)
    current_power_w: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # Geolocation for the map. NULL = unknown → callers fall back to the plug's
    # gateway coordinates (a plug is physically at its gateway's site).
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [Plug power] Per-plug liveness, distinct from the never-written
    # last_seen_at above. last_telemetry_at is stamped on every inbound frame by
    # MQTTManager._persist_telemetry; powered_since re-baselines to "now"
    # whenever telemetry resumes after a PLUG_POWER_STALE_SEC gap (a power
    # cycle). Both NULL until the first frame. plug_is_powered()
    # (services/session_lifecycle.py) reads last_telemetry_at as the freshness
    # signal for the session-start power gate.
    last_telemetry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    powered_since: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [P2] Link each plug to a charger group. NULL = ungrouped/legacy (visible to all users).
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("charger_groups.id", ondelete="SET NULL"), nullable=True)
    # [Tariffs] Per-plug pricing override. NULL = fall back to the plug's
    # group tariff, then the tenant default, then the global COINS_PER_KWH env
    # var — see services/pricing.py resolve_rate_for_plug(). ON DELETE SET
    # NULL so deleting a Tariff just drops this plug back a link in the chain.
    tariff_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("tariffs.id", ondelete="SET NULL"), nullable=True)
    # [Caps] Operator-set per-plug current cap (amps). NULL = the default
    # hardware cutoff (env DEFAULT_PLUG_CAP_A, 16 A on a P110). Feeds circuit
    # admission control (services/caps.py) and is forwarded in the MQTT ON
    # payload; the firmware watchdog enforcing a SUB-16A cap is a pending OTA,
    # so today a sub-default value is admission-advisory (hard at the default).
    max_current_a: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # [Queued charge] Per-plug overrides of the tenant queued-charge defaults
    # (NULL = inherit Tenant.queued_charging_enabled / auto_start_delay_min).
    # Resolved by services/session_start.py queued_charging_enabled() /
    # auto_start_delay(). Mirrors the max_current_a override precedent above.
    queued_charging_enabled: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    auto_start_delay_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # [Discovery] Driver-facing charger specs (0030_plug_specs). NULL until a
    # CPO fills them in on create/edit.
    # rated_power_w: the ADVERTISED spec (what the driver is told the socket
    # supports) — deliberately SEPARATE from max_current_a above, which is
    # load-balancing POLICY (an operator can cap a plug's draw below its
    # rated power for circuit admission). Only feeds the discovery power
    # filter + spec display, never caps.py.
    # connector_type: VARCHAR not a native enum — same rationale as
    # plug_model, connector naming evolves without a migration.
    rated_power_w: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    connector_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    # [Unmetered consumption] Continuous reconciliation state: the plug's OWN
    # today_energy/month_energy readings (get_energy_usage, kWh) the last
    # time we saw them, so the NEXT frame can detect a jump with no ACTIVE
    # session covering it -- energy delivered while the gateway (or the whole
    # site) was unreachable, e.g. a plug manually toggled during an outage.
    # NULL until the first frame carrying these fields arrives (older
    # firmware, or a plug model that doesn't report them, leaves both NULL
    # forever -- reconciliation is skipped for that plug, never falsely
    # tripped on a bogus comparison). Updated by
    # services/mqtt/telemetry.py._persist_telemetry on every frame; see also
    # firmware/main/tapo_protocol.c's tapo_plug_reconcile_idle_baseline, the
    # firmware's own one-shot offline-consumption report (this is the
    # backend-side continuous half of the same detector). Alembic revision
    # 0035_offline_consumption.
    last_today_energy_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_month_energy_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # [Plug hours] (0049_plug_hours, services/plug_hours.py). opening_hours is
    # a list of {"days", "start", "end"} windows in the tenant's local
    # wall-clock (TariffSlot semantics); NULL = open 24x7. A closed plug
    # refuses new starts and bookings; a running session is never stopped.
    # max_session_minutes clamps a start's duration limit (NULL = none).
    # amenities: tags from plug_hours.AMENITY_TAGS. access_note: plain text
    # for drivers, rendered as text, never HTML. none_as_null: clearing writes
    # SQL NULL, not a JSON null.
    opening_hours: Mapped[Optional[list]] = mapped_column(JSONB(none_as_null=True), nullable=True)
    max_session_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    amenities: Mapped[Optional[list]] = mapped_column(JSONB(none_as_null=True), nullable=True)
    access_note: Mapped[Optional[str]] = mapped_column(String(280), nullable=True)
    # [C8 approval mode] "instant" (a booking is BOOKED at once) or "approval"
    # (it starts PENDING until the tenant's CPO approves it). VARCHAR, not a
    # native enum, like plug_model / connector_type; validated by the schema.
    # Alembic revision 0055_reservation_approval.
    reservation_mode: Mapped[str] = mapped_column(String(16), default="instant", server_default=text("'instant'"), nullable=False)
    # [C8] Coins charged when a confirmed booking is a no-show. 0 = no fee.
    # Capped server-side (RESERVATION_NO_SHOW_FEE_MAX_COINS) on write and again
    # when charged; snapshotted onto each reservation at booking time.
    no_show_fee_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), server_default=text("0"), nullable=False)

    # Relationships
    gateway: Mapped[Gateway] = relationship("Gateway", back_populates="plugs")
    sessions: Mapped[List["ChargingSession"]] = relationship("ChargingSession", back_populates="plug", cascade="all, delete-orphan")
    # [P2] The charger group this plug belongs to
    group: Mapped[Optional["ChargerGroup"]] = relationship("ChargerGroup", back_populates="plugs")


class ChargingSession(Base):
    __tablename__ = "charging_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    energy_kwh: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    peak_power_w: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # Staleness signal for the session reaper: stamped by MQTTManager's
    # _persist_telemetry on every reading attributed to this session. NULL
    # until the first reading arrives (the reaper falls back to started_at).
    last_telemetry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Money: NUMERIC(12,2) → Decimal (energy_kwh/peak_power_w stay Float — measurements).
    coins_spent: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    # [Tariffs] The CURRENT-segment coins-per-kWh rate. Resolved
    # (services/pricing.py resolve_rate_window) and snapshotted at session
    # start; a manual tariff edit or reassignment mid-session still never
    # retroactively re-prices this session. [Pricing v2] What it is NOT anymore:
    # a single frozen rate for the whole session. Under a time-of-day tariff it
    # is re-resolved when the session crosses a slot boundary (rate_valid_until,
    # below) and forward-only re-pointed by services/billing.py
    # close_out_segment — energy already metered stays billed at the old rate
    # (frozen into settled_cost_coins), only future energy uses the new one.
    # Every billing path reads the segment state (session_cost), never a bare
    # re-resolve. NULL only for legacy sessions started before this column
    # existed — those fall back to the global COINS_PER_KWH env var.
    rate_coins_per_kwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    # [Auth holds] Authorization hold: coins RESERVED (logically, never
    # debited) at session start — min(available_balance, max_kwh * rate),
    # computed by services/wallet.py available_balance() + services/money.py
    # energy_cost() in routers/sessions.py start_charging_session. This does
    # NOT touch coin_balance or its non-negative CHECK (see the wallet.py
    # module docstring) — it is a read-time reservation, not a write.
    # Consumers:
    #   - finalize_charging_session caps the real debit at
    #     min(final_cost, hold_coins), so a held session can never be billed
    #     more than it reserved (closes the forgiven-overage revenue leak —
    #     SECURITY.md §5 — for every held session); any unspent remainder is
    #     simply released (no money moved for the reservation, so none moves
    #     back — the hold stops counting the moment the session leaves
    #     ACTIVE, since available_balance() only sums ACTIVE sessions).
    #   - mqtt_manager._maybe_auto_stop_on_exhaustion uses this as the
    #     auto-stop threshold instead of the driver's whole wallet balance,
    #     so a session stops when IT exhausts its own reservation, not a
    #     balance a concurrent session may also be holding against.
    # NULL only for legacy sessions started before this column existed —
    # those keep the pre-hold behavior throughout (finalize debits
    # min(final_cost, live balance), forgiving any shortfall; auto-stop
    # thresholds on the live wallet balance). Alembic revision
    # 0012_auth_holds.
    hold_coins: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[SessionStatus] = mapped_column(SQLEnum(SessionStatus, name="session_status", values_callable=lambda x: [e.value for e in x]), default=SessionStatus.ACTIVE, nullable=False)

    # Relationships
    tenant: Mapped[Tenant] = relationship("Tenant", back_populates="sessions")
    user: Mapped[User] = relationship("User", back_populates="sessions")
    plug: Mapped[Plug] = relationship("Plug", back_populates="sessions")
    ledger_transactions: Mapped[List["LedgerTransaction"]] = relationship("LedgerTransaction", back_populates="session")

    # [Session limits] The stop conditions this session was STARTED with,
    # snapshotted verbatim from SessionStartRequest (max_kwh /
    # max_duration_seconds — resolved to firmware-safe UNLIMITED sentinels,
    # never left None/omitted/0, in the MQTT ON payload the gateway actually
    # receives — see services/mqtt_manager.py firmware_duration/
    # firmware_max_kwh). Persisted so the BACKEND can mirror the firmware's
    # local watchdog enforcement on the telemetry path (the firmware cuts the
    # relay but publishes no alarm on those cutoffs, so without this mirror a
    # LIMITED session would linger ACTIVE until the reaper):
    # MQTTManager._maybe_auto_stop_on_limits finalizes with "auto-stopped:
    # energy limit reached" / "auto-stopped: time limit reached" (env toggle
    # AUTO_STOP_ON_LIMITS), and the session reaper sweeps a duration backstop.
    #
    # [Opt-in charging limits, 2026-08-02] NULL is not a legacy edge case —
    # it's the default: a driver who sets no explicit limit gets NULL/NULL
    # here (charge until stopped), and NULL is never limit-auto-stopped
    # (staleness reaping and balance exhaustion still apply — see
    # services/session_start.py begin_active_session for how the auth hold
    # is sized when max_kwh is NULL). Before 2026-08-02 every session always
    # persisted a value here, including the schema defaults (30 kWh / 4 h);
    # a NULL row from before that date is the same "no limit" case, just
    # never chosen deliberately. max_kwh is Float, not Numeric: it's an
    # energy measurement threshold, not money (matches energy_kwh). Alembic
    # revision 0015_session_limits. Appended at the class tail (after the
    # relationships) to ease parallel-branch merges.
    max_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # [Pricing v2 — docs/PRICING_V2_SPEC.md] Segment-accrual state for
    # time-of-day tariffs, written by services/billing.py close_out_segment
    # each time a session crosses a slot boundary mid-charge (triggered by
    # services/pricing.py reprice_session_if_due from the telemetry frame hook
    # and the reaper backstop — Phase 2). All three are NULL for a legacy
    # SINGLE-rate session (started before Pricing v2, or on a flat tariff with
    # no slots): billing then reads rate_coins_per_kwh flat over the whole
    # energy, exactly as before. A NON-NULL rate_segment_start_kwh flips the
    # session into segmented mode:
    #   - settled_cost_coins: coins already accrued for CLOSED segments (the
    #     energy consumed under every prior rate), frozen so a later rate
    #     change never re-prices past energy — same immutability rationale as
    #     rate_coins_per_kwh's snapshot.
    #   - rate_segment_start_kwh: the session's energy_kwh reading at which the
    #     CURRENT (open) segment began; cost from here on = energy above this
    #     marker times the current rate_coins_per_kwh. Forward-only (energy
    #     only rises), so the open-segment energy is never negative.
    #   - rate_valid_until: wall-clock instant the current rate stops applying
    #     (the covering slot's boundary from resolve_rate_window) — a cheap
    #     "recompute the rate at/after this time" trigger the reprice hooks
    #     compare against each frame (a timestamp check, no DB query, until it
    #     passes). NULL for a flat tariff → the session never reprices.
    settled_cost_coins: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    rate_segment_start_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rate_valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # [Payout settlement-marking] Row-ownership replacement for the
    # ended_at/watermark TIME-WINDOW that used to decide which sessions were
    # "unsettled" for GROSS (services/payouts.py's module docstring,
    # "Settlement marking" section). A payout claims its sessions by
    # stamping its own id here in the SAME UPDATE...RETURNING statement that
    # sums their coins_spent (services.payouts.
    # mark_unsettled_sessions_and_sum_gross), so the read (which sessions are
    # unsettled) and the write (mark them settled) can never disagree.
    # NULL = unsettled/eligible for the NEXT payout request, regardless of
    # when ended_at falls relative to any watermark -- this is what closes
    # the race where a session finalizing concurrently with a payout
    # snapshot could land with an ended_at just behind the snapshot's `now`
    # and never be paid out under the old windowed scheme (see "Watermark
    # race (closed)" in services/payouts.py). A CANCELLED payout
    # (routers/cpo/_payouts.py cpo_cancel_payout) resets every session it had
    # claimed back to NULL, freeing them for a future payout instead of
    # stranding them forever behind a cancelled snapshot. Refund/top-up
    # windowing is UNCHANGED by this column -- those stay keyed off the
    # tenant's watermark (Payout.period_end) and each dispute's own
    # resolved_at, exactly as before.
    settled_payout_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("payouts.id", ondelete="SET NULL"), nullable=True
    )

    # [REC-01 follow-up — energy counter reset] The P110/ESP32 wire `kwh` is a
    # SESSION-RELATIVE counter maintained on the device; a mid-session device
    # reboot/reflash (or the ESP32 losing its NVS baseline) restarts that
    # counter near 0. The plain `max(energy_kwh, kwh)` clamp in
    # MQTTTelemetryMixin._persist_telemetry used to freeze billing at the
    # pre-reset peak until the raw counter climbed back past it — every kWh
    # delivered in between went unbilled. These two columns let that clamp
    # re-baseline instead of freezing:
    #   - energy_counter_last_raw_kwh: the last UNADJUSTED wire kwh seen on a
    #     LIVE frame only (never an offline-resync replay — those legitimately
    #     replay older readings out of order and must never look like a
    #     reset). Read only to detect the NEXT regression; never billed from
    #     directly.
    #   - energy_reset_offset_kwh: cumulative energy banked from segments
    #     closed off by a detected reset. Billed energy =
    #     max(energy_kwh, energy_reset_offset_kwh + raw_kwh). NOT NULL /
    #     default 0.0 so every session (including legacy rows predating this
    #     column) reads as "no offset" without a NULL check on the billing hot
    #     path. Persisted (not an in-process dict) so it survives a backend
    #     restart mid-session. Alembic revision 0027_energy_counter_reset.
    energy_counter_last_raw_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    energy_reset_offset_kwh: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)

    # [Charge complete] Driver opt-in (start request or queued charge): when the
    # telemetry path decides the car looks full (services/mqtt/charge_full.py),
    # finalize through the same finalize_charging_session call a driver stop
    # makes. NULL/false = off: the driver is only told. Alembic revision
    # 0044_session_auto_stop_full.
    auto_stop_when_full: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    # [Durable notice state] Once-per-session notices, claimed with
    # UPDATE ... WHERE col IS NULL when the in-memory detector fires (a state
    # transition, never per frame), so a backend restart neither repeats nor
    # loses them. full_notified_at is also the durable "judged fully charged"
    # marker (services/mqtt/charge_full.py). Alembic revision
    # 0051_durable_notice_state.
    full_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    nearly_done_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    power_dropped_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # [Idle fee C1] Terms snapshotted from the plug's tariff at start (NULL =
    # no fee, the default), so a tariff edit never changes a running session.
    # Idle time is tracked as transitions only (services/idle_fee.py):
    # idle_started_at opens a stretch of low draw after the car looked full,
    # idle_seconds banks closed parts of it (-1 = voided: the car drew again
    # after the signal, so no fee for this session). idle_fee_coins is what finalize
    # collected (also included in coins_spent). Alembic revision 0052_idle_fee.
    idle_grace_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    idle_fee_per_min: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    idle_fee_cap: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    idle_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    idle_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    idle_fee_coins: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)

    # [C9 member price] True when rate_coins_per_kwh is the member's own flat
    # GroupMembership.price_per_kwh_override, frozen at start. Such a session
    # never reprices: mark_tenant_sessions_for_reprice skips it and
    # reprice_session_if_due returns early, so a tariff edit or a later change
    # or removal of the override never moves it. NULL = an ordinary tariff
    # session. Alembic revision 0054_member_price_invites.
    member_price_override: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    # Hot-path composite indexes (Alembic revision 0024_session_ledger_indexes):
    # plug_id/status backs "is this plug's session still active", user_id/status
    # backs a driver's active/past sessions, tenant_id/started_at backs CPO
    # session history ordered newest-first.
    #
    # settled_payout_id (Alembic revision 0028_payout_settlement_marking):
    # a plain btree backs the FK lookup and cpo_cancel_payout's free-on-cancel
    # UPDATE; the partial composite backs the new unsettled-sessions query
    # (mark_unsettled_sessions_and_sum_gross / sum_unsettled_session_coins) --
    # only rows with settled_payout_id IS NULL are ever read by that path, so
    # indexing just those keeps the index small and the settled majority of
    # rows out of it entirely (mirrors ix_session_disputes_one_open_per_session's
    # partial-index style).
    __table_args__ = (
        Index("ix_charging_sessions_plug_status", "plug_id", "status"),
        Index("ix_charging_sessions_user_status", "user_id", "status"),
        Index("ix_charging_sessions_tenant_started", "tenant_id", "started_at"),
        Index("idx_charging_sessions_settled_payout_id", "settled_payout_id"),
        Index(
            "idx_charging_sessions_unsettled",
            "tenant_id",
            "status",
            postgresql_where=text("settled_payout_id IS NULL"),
        ),
    )


class LedgerTransaction(Base):
    __tablename__ = "ledger_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="SET NULL"), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False) # money: positive (topup), negative (debit)
    transaction_type: Mapped[TransactionType] = mapped_column(SQLEnum(TransactionType, name="tx_type", values_callable=lambda x: [e.value for e in x]), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Razorpay payment id for topups (e.g. "pay_XXionia"). UNIQUE so a concurrent
    # /verify + webhook for the same payment can't both credit — the second
    # INSERT hits the constraint and is treated as already-credited. NULL for
    # non-topup rows (session debits), and Postgres allows many NULLs under a
    # UNIQUE constraint, so debits are unaffected.
    razorpay_payment_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # money
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [C8] The reservation a RESERVATION_NO_SHOW_FEE row charged for. UNIQUE
    # is the fee's idempotency key (the razorpay_payment_id pattern above):
    # a second charge for the same booking fails the INSERT. NULL elsewhere.
    reservation_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("reservations.id", ondelete="SET NULL"), unique=True, nullable=True)

    # Relationships
    user: Mapped[User] = relationship("User", back_populates="transactions")
    session: Mapped[Optional[ChargingSession]] = relationship("ChargingSession", back_populates="ledger_transactions")

    # Hot-path composite index (Alembic revision 0024_session_ledger_indexes):
    # backs a driver's wallet/ledger feed ordered newest-first.
    __table_args__ = (
        Index("ix_ledger_user_created", "user_id", "created_at"),
    )


# --- [P2] Charger Group Models (Public vs Private Access-Code-Gated) ---

class ChargerGroup(Base):
    """
    Represents a named group of charger plugs managed by a CPO.
    - Public groups: visible and usable by any registered user.
    - Private groups: require an access_code to join. Only members can see
      and use the plugs in the group.
    """
    __tablename__ = "charger_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # is_public: true = open to all registered users, false = access code required
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # access_code: shareable code for private groups (e.g. "SUNRISE2024").
    # NULL for public groups. Must be unique across the platform.
    access_code: Mapped[Optional[str]] = mapped_column(String(20), unique=True, nullable=True)
    # [Tariffs] Group-level pricing override, used for any plug in this group
    # that has no tariff of its own. NULL = fall back to the tenant default,
    # then the global COINS_PER_KWH env var — see services/pricing.py
    # resolve_rate_for_plug(). ON DELETE SET NULL, same rationale as Plug.tariff_id.
    tariff_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("tariffs.id", ondelete="SET NULL"), nullable=True)
    # [Caps] The shared circuit/line capacity (amps) for this group's plugs.
    # NULL = no admission limit (pre-caps behaviour). Session start is admitted
    # only if Σ(effective caps of the group's already-active plugs) + the new
    # plug's cap ≤ this value (services/caps.py). Here a group models one
    # electrical circuit — fits the one-society-one-line primary case; a group
    # spanning multiple lines wants a dedicated Circuit entity (upgrade path).
    max_current_a: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    # Relationships
    tenant: Mapped[Tenant] = relationship("Tenant", back_populates="charger_groups")
    # All plugs assigned to this group
    plugs: Mapped[List[Plug]] = relationship("Plug", back_populates="group")
    # All user memberships (for private groups)
    memberships: Mapped[List["GroupMembership"]] = relationship("GroupMembership", back_populates="group", cascade="all, delete-orphan")


class GroupMembership(Base):
    """
    Many-to-many join table: tracks which users have joined which private groups.
    Created when a user submits a valid access code via POST /api/groups/join.
    Not needed for public groups — those are accessible to all users automatically.
    """
    __tablename__ = "group_memberships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("charger_groups.id", ondelete="CASCADE"), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [C9 member price] The member's own flat coins-per-kWh price on this
    # group's plugs, set by the CPO in the members list. Beats the plug, group
    # and tenant tariffs (and their time-of-day slots) for this member only;
    # frozen onto the session at start (services/pricing.py
    # member_price_override). NULL = the normal tariff chain.
    price_per_kwh_override: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)

    # Relationships
    user: Mapped[User] = relationship("User", back_populates="group_memberships")
    group: Mapped[ChargerGroup] = relationship("ChargerGroup", back_populates="memberships")


# --- Time-Series Telemetry Persistence ---

class TelemetryReading(Base):
    """
    Append-only time-series of raw plug telemetry samples (~1 row/plug/~15s).

    Feeds CPO analytical charts (load graphs, historical energy audits) via
    date_trunc aggregation. Written via a buffered background batch-flush task
    (services/telemetry_persistence.py), NOT per-message, so the live SSE path
    (services/telemetry.py TelemetryStore) is never blocked by DB writes.

    Design notes:
    - BigInteger PK: append-only, high row count over the table's lifetime.
    - tenant_id is denormalized (plug -> gateway -> tenant) so CPO charts can
      filter without a join on a hot analytical query. FK + CASCADE matches the
      Gateway/ChargingSession convention.
    - session_id is nullable / SET NULL: telemetry can arrive with no active
      session (idle plug), and deleting a session must not erase audit history.
    - status is a plain String (not a PG enum): it is a raw firmware signal that
      may evolve; a PG enum would need a migration to extend.
    - No relationship() back-refs on Plug/ChargingSession/Tenant: this is a
      high-cardinality child that should never be exposed as a lazy-loadable
      collection.
    """
    __tablename__ = "telemetry_readings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="SET NULL"), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    power_w: Mapped[float] = mapped_column(Float, nullable=False)
    energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)   # session-relative kWh, as reported by firmware
    voltage_v: Mapped[float] = mapped_column(Float, nullable=False)
    current_a: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # raw firmware signal

    # Indexes MUST be declared here: create_all() (db.py init_db) is the only
    # schema path; schema.sql is never executed. Each composite maps 1:1 to a
    # query shape: plug load graph, per-session series, tenant-scoped aggregation.
    __table_args__ = (
        Index("idx_telemetry_plug_recorded", "plug_id", "recorded_at"),
        Index("idx_telemetry_session_recorded", "session_id", "recorded_at"),
        Index("idx_telemetry_tenant_recorded", "tenant_id", "recorded_at"),
    )


# --- Gateway / Plug Events (alarms, faults, operational notices) ---

class GatewayEvent(Base):
    """
    Operational events raised by a gateway/plug: firmware safety alarms
    (THERMAL_CUTOFF, OVERCURRENT_CUTOFF, UNAUTHORIZED_ON), OTA lifecycle
    notices, and backend-detected conditions. Surfaced to the CPO portal as an
    alert feed so an operator can see, e.g., a plug that was switched on
    out-of-band (physical button / Tapo app) with no authorized session.

    Design notes mirror TelemetryReading:
    - event_type / severity are plain Strings, not PG enums: they are raw
      firmware/operational signals that evolve without a schema migration.
    - tenant_id is denormalized (gateway -> tenant) so the CPO feed filters
      without a join. plug_id is nullable (some events are gateway-wide).
    - acknowledged lets an operator clear an alert from the active feed
      without deleting the audit row. Pure forensic records (the fw 2.8.0
      GATEWAY_BOOT / PLUG_RECOVERED reports) are inserted already
      acknowledged, so True does not always mean an operator acted
      (services/mqtt/alarms.py _PRE_ACKED_EVENT_TYPES).
    """
    __tablename__ = "gateway_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    gateway_id: Mapped[str] = mapped_column(String(50), ForeignKey("gateways.id", ondelete="CASCADE"), nullable=False)
    plug_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="SET NULL"), nullable=True)
    # e.g. "UNAUTHORIZED_ON", "THERMAL_CUTOFF", "OVERCURRENT_CUTOFF", "OTA_FAILED"
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    # "critical" | "warning" | "info" — drives feed styling / prioritization.
    severity: Mapped[str] = mapped_column(String(16), default="warning", nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        Index("idx_gateway_events_tenant_created", "tenant_id", "created_at"),
        Index("idx_gateway_events_gateway_created", "gateway_id", "created_at"),
    )


class GatewayLog(Base):
    """
    Raw firmware WARN/ERROR log lines forwarded over MQTT (TD#28,
    `amphive/gateways/{gw}/logs`, fw >= 2.1.0-direct — see
    firmware/main/main.c log_forward_task and docs/MQTT_CONTRACT.md). A
    diagnostics feed distinct from GatewayEvent: these are raw ESP-IDF log
    lines (not structured alarm/event payloads), so a CPO/operator can see
    what a deployed gateway printed without a serial cable. No socket/notify
    fan-out — see services/mqtt/logs.py's module docstring.

    Design notes mirror GatewayEvent/TelemetryReading:
    - level is a plain String, not a PG enum — mirrors the firmware's own
      E/W/I/D/V letters (mapped to error/warning/info), not a fixed schema.
    - tenant_id is denormalized (gateway -> tenant) so the CPO/admin feeds
      filter without a join.
    - message is capped at 220 chars — firmware truncates lines to
      LOG_FWD_LINE_MAX (200) before publishing; 220 leaves headroom.
    - Pruned by services/session_reaper.py reap_gateway_logs_once() per
      GATEWAY_LOGS_RETENTION_DAYS (default 14) — much shorter than
      GatewayEvent/TelemetryReading retention since this is high-volume,
      low-value-per-row diagnostic noise, not an audit trail.
    """
    __tablename__ = "gateway_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    gateway_id: Mapped[str] = mapped_column(String(50), ForeignKey("gateways.id", ondelete="CASCADE"), nullable=False)
    # "error" | "warning" | "info" — mapped from the firmware's E/W/I/D/V
    # level letter (see services/mqtt/logs.py's log_line_level port).
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(String(220), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        Index("idx_gateway_logs_tenant_created", "tenant_id", "created_at"),
        Index("idx_gateway_logs_gateway_created", "gateway_id", "created_at"),
    )


class FirmwareRelease(Base):
    """
    Admin-registered firmware release catalog (feat/ota-version-picker) —
    replaces "hand-paste a firmware URL" with a version picker on the CPO
    OTA flow (GET /api/cpo/firmware-releases lists the active ones).

    Images are NOT stored/uploaded here — `url` just points at wherever the
    image already lives (today: `https://fw.amphive.app:8443/<file>`,
    see docs/FIRMWARE.md §7 "Publishing an OTA image"). An admin registers a
    version + its already-published URL via POST /api/admin/firmware-releases
    after running the existing publish runbook; binary upload/storage through
    this table is a deliberate follow-up, not part of this cut.

    - `version` is UNIQUE — one row per firmware version string (e.g.
      "2.3.0-direct", matching `firmware/CMakeLists.txt`'s PROJECT_VER
      format). Free-text, not a PG enum: new versions ship constantly.
    - `url` mirrors CpoGatewayOtaRequest.firmware_url's contract — must be
      `https://`, since direct-MQTT gateways fetch images across the public
      internet and fw >= 1.4.0 refuses plain http anyway.
    - `is_active` is a soft flag (DELETE would break any past-OTA audit
      trail/detail string referencing the release); deactivated releases
      drop out of the CPO picker but stay visible to admins.
    - No chip/target column: the fleet is single-hardware (ESP32-C3, see
      docs/FIRMWARE.md §6) today, so a column with exactly one possible
      value would be pure speculation — add it if/when a second target
      ships.
    - Ordering (both admin and CPO list endpoints) is done in Python via
      services/versioning.version_sort_key — a semver-aware key, not a raw
      string sort, so "2.10.0" correctly ranks above "2.9.0".
    """
    __tablename__ = "firmware_releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        Index("idx_firmware_releases_active", "is_active"),
    )


# --- CPO Admin Audit Trail ---

class AuditLog(Base):
    """
    Record of CPO admin actions in this multi-tenant billing system: gateway/
    plug/group create-delete, status changes, and access-code regeneration
    (TD#26 — there was previously no accountability trail for admin actions).
    Written by services/audit.py (record_audit / try_record_audit), called
    from routers/cpo.py after each mutating admin action's own commit has
    already landed. Read via GET /api/cpo/audit.

    Design notes mirror GatewayEvent:
    - action / target_type are plain Strings, not PG enums: the action
      taxonomy (e.g. "gateway.create", "plug.status_change",
      "access_code.regen") is expected to grow without a schema migration.
    - tenant_id is nullable + CASCADE (revision 0025_user_disable relaxed the
      original NOT NULL): tenant-scoped CPO actions carry their tenant as
      before (deleting a tenant deletes its audit trail along with everything
      else it owns), while PLATFORM-level admin actions — e.g. an admin
      disabling a tenant-less driver or adjusting their balance, where neither
      the actor (platform admins have tenant_id NULL by design) nor the target
      has a tenant — audit with tenant_id NULL instead of being unrecordable.
      NULL rows never surface in the tenant-scoped GET /api/cpo/audit (an
      equality filter skips them); they are read via GET /api/admin/audit.
    - actor_user_id is nullable + SET NULL: the acting user's account must
      stay deletable without erasing the audit trail (same rationale as
      LedgerTransaction.session_id's nullable-on-delete).
    - target_id is a String even though gateway ids are natively strings and
      plug/group ids are ints — one column that fits either FK'd resource
      without a polymorphic-FK setup.
    - detail is free-form Text, not a fixed-shape column: different actions
      carry different context (e.g. an old -> new status transition).
    - No relationship() back-refs on Tenant/User: like TelemetryReading and
      GatewayEvent, this is a high-cardinality append-only log that should
      never be a lazy-loadable collection.
    """
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # e.g. "gateway.create", "gateway.delete", "plug.create", "plug.delete",
    # "plug.status_change", "plug.maintenance_enter"/"..._clear",
    # "group.create", "group.delete", "access_code.regen", and the payout
    # money ops "payout.request", "payout.mark_paid", "payout.cancel",
    # "topup.create" (offline cash top-up)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    # e.g. "gateway", "plug", "group", "payout"
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        Index("idx_audit_logs_tenant_created", "tenant_id", "created_at"),
    )


# --- Driver Notifications ---

class Notification(Base):
    """
    Per-user notification feed (drivers first — most notify() call sites are
    driver-facing session/wallet/safety events; the CPO alarm feed
    historically stayed on gateway_events instead). As of the orphan-OFF
    operator alert (mqtt/status.py._republish_off_for_orphaned_plugs, the
    first CPO-targeted bell notification: user_id there is a CPO, not a
    driver), this feed is no longer driver-EXCLUSIVE — it's just per-USER,
    and a CPO's user_id works exactly like a driver's. gateway_events remains
    the primary structured operator alert/audit feed (GET /api/cpo/events);
    this row type is for the rarer one-off "you should know this happened"
    push to a specific person, driver or CPO. Written by
    services/notifications.py at the session lifecycle / wallet / safety /
    ops emit points, delivered live over Socket.io (user room) + Web Push,
    and listed by GET /api/notifications.

    Design notes mirror GatewayEvent:
    - type/severity are plain Strings, not PG enums — the set evolves without
      a schema migration ("session_stopped", "low_balance", "charger_offline",
      "safety_cutoff", "topup_credited", "orphan_off", ...).
    - plug_id/session_id are nullable SET NULL context refs: deleting a plug
      or session must not erase a user's notification history.
    - read (not "acknowledged") — driver-facing wording; flipping it hides the
      row from the unread badge without deleting the audit trail.
    """
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="info", nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(String(500), nullable=False)
    plug_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="SET NULL"), nullable=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="SET NULL"), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        # Feed query: newest N for a user; unread-count query filters read=false.
        Index("idx_notifications_user_created", "user_id", "created_at"),
    )


class PushSubscription(Base):
    """
    A browser Web-Push subscription (one row per browser/device the user
    enabled push on). endpoint is the push service URL and is globally unique
    by construction; p256dh/auth are the client keys pywebpush encrypts
    against. Rows are pruned when the push service reports the subscription
    gone (404/410) or the user disables push.
    """
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    auth: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)


# --- CPO Payout / Settlement Ledger ---
#
# Record-keeping only: there is NO bank/UPI/payment-gateway integration here.
# A CPO requests a payout of its unsettled driver-coin earnings (snapshotted
# into a REQUESTED row); the platform operator (admin) marks it PAID once the
# transfer has happened out-of-band (bank/UPI, outside this app). This is the
# other half of the money loop from the driver-side Razorpay top-up — see
# services/payouts.py for the earnings/watermark math and routers/cpo.py for
# the endpoints.

class PayoutStatus(str, enum.Enum):
    REQUESTED = "requested"
    PAID = "paid"
    CANCELLED = "cancelled"


class Payout(Base):
    """
    A settlement snapshot for one tenant over one window [period_start,
    period_end): the gross coins collected from that tenant's COMPLETED
    sessions ending in the window, the platform's cut, and the net owed to
    the CPO. Windows are computed from a rolling per-tenant watermark (see
    services.payouts.tenant_settlement_watermark) — MAX(period_end) over the
    tenant's non-CANCELLED payouts — so consecutive requests cover disjoint,
    contiguous ranges and a CANCELLED payout frees its window for a later
    request.

    Status lifecycle: REQUESTED -> PAID (admin marks paid, out-of-band
    transfer already happened) or REQUESTED -> CANCELLED (CPO or admin frees
    the window without paying). Both transitions are made under a row lock
    (SELECT ... FOR UPDATE on this row) with the current status re-checked,
    so a double mark_paid/cancel (or a race between the two) settles exactly
    once — mirrors the finalize_charging_session double-stop guard. Terminal
    states (PAID/CANCELLED) never transition further. The REQUESTED-payout
    uniqueness-per-tenant check and the watermark read that seeds a new
    request are themselves serialized by row-locking the tenant (see
    routers/cpo.py) so two concurrent requests can't double-settle the same
    window.

    Design notes mirror GatewayEvent/TelemetryReading: no relationship()
    back-refs on Tenant/User — this is an append-mostly financial log that
    should never be a lazy-loadable collection.
    """
    __tablename__ = "payouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    # Half-open settlement window [period_start, period_end) this payout
    # covers, so a boundary timestamp can never be double-counted across two
    # payouts (see services.payouts.sum_completed_session_coins).
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Money: NUMERIC(12,2) -> Decimal, via services.money.to_money (see the
    # money note in that module). platform_fee_coins + net_coins == gross_coins
    # for a tenant with no offline top-ups in the window; if the CPO already
    # issued OfflineTopup cash credits since the watermark, net_coins is
    # reduced by that amount (services.payouts.tenant_earnings_summary's
    # available_pool_coins) so the same earnings are never paid out twice —
    # once as cash, once by bank/UPI. gross_coins/platform_fee_coins still
    # reflect the tenant's true session earnings for the window either way.
    gross_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    platform_fee_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    net_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[PayoutStatus] = mapped_column(SQLEnum(PayoutStatus, name="payout_status", values_callable=lambda x: [e.value for e in x]), default=PayoutStatus.REQUESTED, nullable=False)
    requested_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Composite covers both the "does tenant X have a REQUESTED payout"
    # existence check and plain tenant-scoped listing (tenant_id is the
    # leading column, so it also serves tenant_id-only lookups).
    __table_args__ = (
        Index("idx_payouts_tenant_status", "tenant_id", "status"),
    )


# --- CPO Offline (cash) Top-ups ---

class OfflineTopup(Base):
    """
    A CPO-initiated cash top-up: an operator collects a payment from a driver
    offline (cash) and credits the equivalent coins to their AmpHive wallet,
    funded entirely from the CPO's OWN unsettled net earnings pool — never
    coins created from nothing. routers/cpo/_topups.py POST /api/cpo/topups
    is the only writer; the amount is capped at
    services.payouts.tenant_earnings_summary()'s available_pool_coins
    (unsettled net earnings since the settlement watermark, minus top-ups
    already issued in that same window).

    Every top-up also writes a driver-side LedgerTransaction (transaction_type
    CPO_TOPUP) so it appears in the driver's own wallet ledger like any other
    credit — this table is the CPO-side accounting record (which tenant
    funded it, which operator actioned it, for which driver) that the
    earnings/payout-watermark math reads back so a CPO can never draw a bank
    payout AND a cash top-up from the same earnings (see Payout.gross_coins's
    comment above).

    Design notes mirror AuditLog:
    - actor_user_id / driver_user_id are nullable + SET NULL: the acting
      operator's or the driver's account may later be deleted without erasing
      the tenant's top-up history — the payout-watermark math must keep
      reading it correctly for the life of the tenant, not just while both
      users still exist.
    - note is free-form, capped short (unlike AuditLog.detail's Text): this is
      a driver-facing/CPO-facing memo ("cash, pump 3"), not an internal log.
    """
    __tablename__ = "offline_topups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    actor_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    driver_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    amount_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # [Promo codes] Set when this top-up was a driver redeeming one of the
    # tenant's promo codes (POST /api/wallet/redeem) rather than a cash
    # top-up keyed in by an operator. The pool and payout math is identical
    # for both, which is the point: a promo credit is just an offline top-up
    # the driver triggered. Alembic revision 0047_promo_codes.
    promo_code_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("promo_codes.id", ondelete="SET NULL"), nullable=True)

    # Leading tenant_id backs both the tenant-scoped listing and the
    # watermark-window SUM query (services.payouts.sum_offline_topups) —
    # same shape as Payout/GatewayEvent/AuditLog's tenant+created_at index.
    __table_args__ = (
        Index("idx_offline_topups_tenant_created", "tenant_id", "created_at"),
    )


class PromoCode(Base):
    """[Promo codes] A CPO-issued code a driver redeems for charging credit,
    funded from the issuing tenant's own offline top-up pool.

    Only the SHA-256 hex digest of the code is stored (same scheme as
    PasswordResetToken.token_hash): the plain code is returned once by
    POST /api/cpo/promos and never again. Codes are 16 characters from an
    unambiguous 31-symbol alphabet (about 79 bits), so an unsalted digest is
    not practically reversible even with the last 4 characters kept as
    `code_hint` for the CPO's list. Nothing is reserved at creation: the pool
    is checked at redemption (routers/payments.py redeem_promo_code), which
    then writes an ordinary OfflineTopup row, so payouts need no new math.

    Redemption limits are counts of PromoRedemption rows, taken while the code
    row is locked. Codes are never deleted, only disabled (disabled_at).
    Alembic revision 0047_promo_codes.
    """
    __tablename__ = "promo_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    code_hint: Mapped[str] = mapped_column(String(4), nullable=False)
    amount_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # NULL = never expires.
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    max_redemptions: Mapped[int] = mapped_column(Integer, nullable=False)
    per_user_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    note: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    disabled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("amount_coins > 0", name="ck_promo_codes_amount_positive"),
        CheckConstraint("max_redemptions >= 1", name="ck_promo_codes_max_redemptions"),
        CheckConstraint("per_user_limit >= 1", name="ck_promo_codes_per_user_limit"),
        Index("idx_promo_codes_tenant_created", "tenant_id", "created_at"),
    )


class PromoRedemption(Base):
    """[Promo codes] One redemption of a PromoCode by a driver, pointing at the
    OfflineTopup it created. user_id is SET NULL rather than CASCADE so a
    removed account can never free up redemptions (closed accounts are
    tombstoned anyway, so in practice it stays set)."""
    __tablename__ = "promo_redemptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code_id: Mapped[int] = mapped_column(Integer, ForeignKey("promo_codes.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    offline_topup_id: Mapped[int] = mapped_column(Integer, ForeignKey("offline_topups.id", ondelete="CASCADE"), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    # Backs both limit counts (per code, and per code + user).
    __table_args__ = (
        Index("idx_promo_redemptions_code_user", "code_id", "user_id"),
    )


# --- Tariffs (per-CPO/per-site pricing) ---

class Tariff(Base):
    """
    A named coins-per-kWh pricing plan a tenant (CPO) defines and assigns to
    a plug, a charger group, or as the tenant's default — replacing the old
    single global COINS_PER_KWH env var with per-CPO/per-site rates.

    Resolution (services/pricing.py resolve_rate_for_plug), first match wins:
        plug.tariff_id -> plug.group.tariff_id -> tenant.default_tariff_id
        -> the global COINS_PER_KWH env var (legacy fallback)

    The resolved rate is SNAPSHOTTED onto ChargingSession.rate_coins_per_kwh
    at session start and never re-resolved for that session: editing a
    Tariff's price_per_kwh, or reassigning a plug/group/tenant to a different
    tariff, must not retroactively change the bill for a session already in
    flight or already completed. All billing paths (finalize_charging_session,
    the mqtt_manager balance-exhaustion auto-stop, the live TelemetryStore
    cost calc) read the session's snapshot, not this table, directly.

    No relationship() back-refs to Plug/ChargerGroup/Tenant: those tables also
    hold a Tenant<->Tariff-style FK pair in the opposite direction
    (Tenant.default_tariff_id -> Tariff.id vs. Tariff.tenant_id ->
    Tenant.id), which SQLAlchemy can't auto-disambiguate into a relationship()
    without explicit foreign_keys= wiring on both sides. Every call site
    resolves via explicit `select(Tariff)...` queries instead (matching how
    the rest of this codebase already reads Plug.group_id / ChargerGroup
    without relying on lazy relationship attributes across the async
    boundary).
    """
    __tablename__ = "tariffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Money: NUMERIC(12,2) → Decimal, same convention as the wallet columns
    # (services/money.to_money). Coins charged per kWh consumed under this plan.
    price_per_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), onupdate=text("CURRENT_TIMESTAMP"), nullable=False)
    # [Idle fee C1] Opt-in, 0 = off: once the car looks full and idle_grace_min
    # more minutes pass, idle_fee_per_min coins per whole idle minute, at most
    # idle_fee_cap per session. Snapshotted onto the session at start.
    # Alembic revision 0052_idle_fee.
    idle_grace_min: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    idle_fee_per_min: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), server_default="0", nullable=False)
    idle_fee_cap: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), server_default="0", nullable=False)


class TariffSlot(Base):
    """
    A time-of-day pricing slot within a Tariff (Pricing v2 — see
    docs/PRICING_V2_SPEC.md). A Tariff may own many slots; each names a
    coins-per-kWh price that applies during a half-open minute-of-day window
    [start_min, end_min) on the weekdays selected by days_mask, interpreted in
    the owning tenant's local WALL-CLOCK (Tenant.timezone). When no slot covers
    a given instant the plug bills at the parent Tariff's flat price_per_kwh —
    the slot layer is a strict refinement, never removing the flat fallback
    (services/pricing.py resolve_rate_window / _slot_rate_and_bound).

    A window that wraps past midnight (e.g. a 22:00–06:00 night rate) is
    modelled as TWO slots, [1320,1440) and [0,360), so every slot stays within
    a single local day and resolution needs no cross-day span logic.

    Phase 1 is SCHEMA + RESOLUTION + BILLING HELPERS only: no slots are created
    yet and no live billing path reads them, so current billing is unchanged.

    No relationship() back-ref to Tariff — call sites load a tariff's slots via
    an explicit `select(TariffSlot).where(TariffSlot.tariff_id == ...)`,
    matching how Tariff itself is resolved across the async boundary.
    """
    __tablename__ = "tariff_slots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Owning tariff. CASCADE: a slot is meaningless without its tariff (mirrors
    # the tenant-ownership CASCADE convention). Indexed — every resolution
    # loads a tariff's slots by tariff_id.
    tariff_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tariffs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Half-open minute-of-day window [start_min, end_min), local wall-clock.
    # start_min in 0..1439 (inclusive); end_min in 1..1440 (1440 == midnight /
    # end-of-day). SmallInteger: a minute-of-day never exceeds 1440.
    start_min: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    end_min: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Money: NUMERIC(12,2) -> Decimal (services/money.to_money), same
    # convention as Tariff.price_per_kwh.
    price_per_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # Weekday bitmask, Mon=bit0 .. Sun=bit6; 127 = all seven days. A slot is
    # active on weekday w iff (days_mask >> w) & 1. server_default 127 so a
    # slot inserted without one applies every day.
    days_mask: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=127, server_default=text("127"))


# --- Session Disputes / Refunds (coins-only remedy) ---

class DisputeStatus(str, enum.Enum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"


class SessionDispute(Base):
    """
    Driver-initiated dispute against a finished ChargingSession, resolved by
    the CPO that owns the session's plug (backend/routers/sessions.py POST
    /api/sessions/{id}/dispute to file; backend/routers/cpo.py GET
    /api/cpo/disputes + POST /api/cpo/disputes/{id}/resolve to list/resolve).

    Coins-only remedy: there is no Razorpay money-out path. An APPROVED
    dispute credits the driver's coin wallet via services/wallet.credit_wallet
    and writes a REFUND LedgerTransaction referencing the session — the same
    wallet the driver spent from, never a card/UPI reversal (see
    MARKET_GAP_ANALYSIS.md §3 "Refunds").

    At most one OPEN dispute may exist per session — enforced below by a
    partial unique index (DB-level backstop, not just app-level
    check-then-insert), so a double-submit race can't create two. A session
    can still accumulate several *resolved* disputes over time (e.g. re-filed
    after a REJECTED one; each APPROVED one carries its own refund_coins) —
    the resolve endpoint enforces that the sum of a session's APPROVED
    refund_coins never exceeds that session's coins_spent, row-locking the
    session so two concurrent approvals on the same session serialize.

    tenant_id is denormalized from the session's plug -> gateway -> tenant
    chain (mirrors TelemetryReading/GatewayEvent/AuditLog) so the CPO-scoped
    list/resolve endpoints filter with a single indexed equality, no join.
    """
    __tablename__ = "session_disputes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    driver_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[DisputeStatus] = mapped_column(SQLEnum(DisputeStatus, name="dispute_status", values_callable=lambda x: [e.value for e in x]), default=DisputeStatus.OPEN, nullable=False)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Money: NUMERIC(12,2) -> Decimal, same convention as every other coin
    # amount (services/money.to_money). NULL until resolved, and stays NULL
    # on REJECTED — only an APPROVED dispute ever carries a refund amount.
    refund_coins: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        # DB-level backstop for "at most one OPEN dispute per session": a
        # partial unique index over rows where status = 'open'. Resolved rows
        # fall outside the predicate, so this never blocks a session from
        # accumulating multiple resolved disputes over time — only a second
        # simultaneously-open one collides. The router catches the resulting
        # IntegrityError on a double-submit race and returns 409 instead of
        # a raw 500 (same pattern as _credit_topup / cpo_setup).
        Index(
            "ix_session_disputes_one_open_per_session",
            "session_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )


# --- Plug Problem Reports ("report a problem with this charger") ----------

class PlugReportStatus(str, enum.Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class PlugReport(Base):
    """
    Driver-initiated "report a problem with this charger" flag — POST
    /api/plugs/{plug_id}/report — reviewed by the CPO owning the plug's
    tenant (backend/routers/cpo/_plug_reports.py GET /api/cpo/plug-reports +
    POST /api/cpo/plug-reports/{id}/resolve).

    Deliberately NOT bolted onto SessionDispute: a plug report needs no
    session (a driver can flag hardware damage without ever having charged
    there) and carries no money — there is no refund/coupled remedy, only a
    status lifecycle (open -> acknowledged -> resolved) with an optional
    operator note. Mirrors SessionDispute's shape (denormalized tenant_id,
    resolved_at/resolved_by_user_id) everywhere the two concepts overlap.

    On creation the router also writes a GatewayEvent
    (event_type="DRIVER_PROBLEM_REPORT", severity="warning") so the EXISTING
    CPO alert strip (components/CpoAlerts.jsx) and Health nav badge pick it
    up — this table itself feeds no alert pipeline of its own. Acknowledging
    that GatewayEvent (the existing per-event ack endpoint) is independent of
    resolving this PlugReport row; a CPO can clear one without the other.

    No "one open report per plug" constraint (contrast SessionDispute's
    partial unique index): multiple drivers may independently flag the same
    charger, and each of their reports is tracked and resolved on its own —
    a second report on an already-flagged plug is not a conflict, just
    corroborating signal.

    tenant_id is denormalized at creation (from the plug's gateway -> tenant
    chain, the router resolves it, not a relationship) so the CPO-scoped
    list/resolve endpoints filter with a single indexed equality — same
    convention as GatewayEvent/TelemetryReading/SessionDispute.
    """
    __tablename__ = "plug_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    driver_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # "damaged" | "wrong_info" | "unsafe" | "other" — validated in
    # PlugReportCreateRequest, not a PG enum: a small, driver-facing taxonomy
    # that may grow without a schema migration (same rationale as
    # GatewayEvent.event_type / Notification.type).
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[PlugReportStatus] = mapped_column(SQLEnum(PlugReportStatus, name="plug_report_status", values_callable=lambda x: [e.value for e in x]), default=PlugReportStatus.OPEN, nullable=False)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        Index("ix_plug_reports_tenant_created", "tenant_id", "created_at"),
        Index("ix_plug_reports_plug", "plug_id"),
    )


class PlugReview(Base):
    """
    Driver-authored star review of a public charger, POST
    /api/plugs/{plug_id}/reviews. Shows on the discovery map (aggregate
    avg_rating + review_count) and in the plug's "Photos & reviews" panel.

    Trust model: VERIFIED CHARGERS ONLY. Unlike PlugReport (any driver who can
    SEE the plug may flag it), a review requires the author to have a finished
    ChargingSession on this plug (status completed|paid), the router enforces
    that gate, so a driver can't rate a charger they never used. Public read is
    unauthenticated (part of pre-signup discovery); writing needs sign-in.

    UNIQUE(driver_user_id, plug_id): one standing review per driver per plug.
    A re-submit is an EDIT (the router upserts on the IntegrityError, same
    idempotency trick as UserFavorite/PlugWatch), never a duplicate row, so
    the aggregate can't be ballot-stuffed by one account. Declared as a unique
    INDEX (not UniqueConstraint) so 0039's `CREATE UNIQUE INDEX` DDL matches the
    model kind (test_migrations.py flags drift otherwise, see UserFavorite).

    tenant_id is denormalized from the plug -> gateway -> tenant chain at
    creation (same convention as PlugReport) so any future CPO-scoped read
    filters on one indexed equality. rating is a plain Integer bounded 1..5 in
    PlugReviewCreateRequest (no PG enum, same rationale as PlugReport.category).
    body is nullable: a rating with no prose is allowed.
    """
    __tablename__ = "plug_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    driver_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        Index("uq_plug_reviews_user_plug", "driver_user_id", "plug_id", unique=True),
        Index("ix_plug_reviews_plug", "plug_id"),
    )


class PlugPhotoStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class PlugPhoto(Base):
    """
    A driver-submitted photo of a public charger, POST
    /api/plugs/{plug_id}/photos. HELD FOR APPROVAL: a new upload lands PENDING
    and is invisible on the public map until a CPO/admin approves it
    (routers/cpo/_plug_photos.py). Only APPROVED photos are shown to anonymous
    callers; the uploader also sees their own PENDING ones.

    Same verified-charger gate as PlugReview (the router enforces a finished
    ChargingSession on this plug) and the same denormalized tenant_id (plug ->
    gateway -> tenant) so the CPO moderation queue filters on one indexed
    equality. `object_name` is the file's name inside the photo folder (kept
    alongside `url`, "local:<object_name>", which is not a web address and is
    never sent to clients) so a REJECT can delete
    the stored bytes, not just hide the row: unlike a review, a rejected photo
    must actually leave storage.

    Bytes live in the PRIVATE photo folder (PLUG_PHOTO_DIR,
    services/photo_publish.py) and are served only through
    GET /api/plugs/{id}/photos/{photo_id}/image; this table stores only metadata
    + the moderation lifecycle (pending -> approved | rejected, with
    reviewed_at/by).
    """
    __tablename__ = "plug_photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    uploaded_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    object_name: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[PlugPhotoStatus] = mapped_column(SQLEnum(PlugPhotoStatus, name="plug_photo_status", values_callable=lambda x: [e.value for e in x]), default=PlugPhotoStatus.PENDING, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        Index("ix_plug_photos_tenant_status", "tenant_id", "status"),
        Index("ix_plug_photos_plug_status", "plug_id", "status"),
    )


# --- GST Tax Invoices ---

class Invoice(Base):
    """
    A formal numbered GST tax invoice for one finished, billed
    ChargingSession — the legally-required document Indian commercial
    charging must issue that the session receipt payload
    (finalize_charging_session's return dict) has never itself been.

    India intra-state GST ONLY: a single combined rate (env `GST_RATE_PCT`,
    default 18.0 — services/invoices.py gst_rate_pct()) is charged
    INCLUSIVE in the coins the driver already paid (1 coin = ₹1); the
    CGST/SGST (intra-state) vs. IGST (inter-state) split is explicitly OUT
    OF SCOPE — this app doesn't geo-verify the driver and CPO are in the
    same state, so it can't determine which applies. The combined-rate
    total/tax figures are still legally correct, just not itemized into
    their two intra-state halves on the printed line.

    One invoice per session (UNIQUE session_id) — services/invoices.py
    issue_invoice_for_session() is idempotent: a repeat call for an
    already-invoiced session returns the existing row rather than minting a
    second one, enforced by this UNIQUE constraint (+ an IntegrityError
    catch for the concurrent-first-issue race), not just a pre-check.
    invoice_number is allocated sequentially per tenant under a
    `SELECT ... FOR UPDATE` on Tenant.next_invoice_seq, so two concurrent
    first-issues for the same tenant never mint the same number.

    Immutable snapshot: seller identity (seller_legal_name/seller_gstin,
    copied from Tenant.legal_name/gstin) and the billed line
    (energy_kwh/rate_coins_per_kwh, copied from the session) are frozen onto
    the invoice at issue time so a later Tenant profile edit — or, in
    principle, any change to the underlying session — never rewrites an
    already-issued invoice. Same immutability rationale as
    ChargingSession.rate_coins_per_kwh.

    FKs all CASCADE (tenant_id/session_id/driver_user_id), mirroring
    ChargingSession's own FK choices: an Invoice is a child record of a
    session which itself already cascades away with its tenant/user/plug,
    and session_id's NOT NULL + UNIQUE pairing (every invoice has exactly
    one owning session) rules out ON DELETE SET NULL.
    """
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="CASCADE"), unique=True, nullable=False)
    driver_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # e.g. "ACME-2026-27-00001": {tenant.invoice_prefix, or a tenant-scoped
    # fallback if unset}-{financial year}-{seq:05d}. UNIQUE is GLOBAL (one
    # numbering namespace across all tenants) even though `seq` counts per
    # tenant, so services/invoices.py's fallback prefix folds in the tenant
    # id rather than a bare constant — see that module's
    # issue_invoice_for_session for why a shared constant fallback would let
    # two different unconfigured tenants collide on the same number.
    invoice_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    # Money: NUMERIC(12,2) → Decimal, via services.money.to_money (see the
    # money note in that module). amount_coins == total_inr (1 coin = ₹1);
    # kept as two columns because "coins debited from the wallet" and "the
    # invoice's face total in rupees" are distinct legal/accounting concepts
    # even though numerically identical under the current 1:1 peg.
    amount_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    taxable_value_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gst_rate_pct: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gst_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    # Seller snapshot — immune to a later Tenant.legal_name/gstin edit.
    seller_legal_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    seller_gstin: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)

    # Billed-line snapshot — energy_kwh/rate_coins_per_kwh are already
    # immutable on the session itself post-completion, but copied here too
    # so rendering an invoice never needs a join back to charging_sessions.
    energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    rate_coins_per_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    # Leading tenant_id also serves plain tenant-scoped lookups (GET
    # /api/cpo/invoices) — same "one composite covers both" reasoning as
    # idx_payouts_tenant_status / idx_notifications_user_created.
    __table_args__ = (
        Index("idx_invoices_tenant_issued", "tenant_id", "issued_at"),
    )


# --- Plug Reservations (book a time slot) ---

class ReservationStatus(str, enum.Enum):
    BOOKED = "booked"          # future/current hold; blocks other bookings + starts
    CANCELLED = "cancelled"    # withdrawn by the owner or the tenant's cpo/admin
    FULFILLED = "fulfilled"    # the holder started a session inside the window
    EXPIRED = "expired"        # no-show: grace after start_at lapsed unfulfilled
    # [C8 approval mode] A request on a plug whose reservation_mode is
    # "approval": blocks overlapping bookings (and counts toward the per-user
    # cap) but never authorizes or blocks a session start. The tenant's CPO
    # approves (-> BOOKED) or declines (-> DECLINED); one still PENDING at
    # start_at lazily flips to EXPIRED. Added via ALTER TYPE in migration
    # 0055_reservation_approval (the 0026/0038 pattern).
    PENDING = "pending"
    DECLINED = "declined"


class Reservation(Base):
    """
    A driver's booked time window on a plug (feat/reservations, 2026-07-12 —
    the private society/office use case: group members book a slot on their
    shared charger; during [start_at, end_at) only the holder may start a
    session, enforced under the plug row lock in
    routers/sessions.py start_charging_session).

    No coin hold: the hold is purely on the plug's time. [C8] The only money
    movement is the optional, capped no-show fee (no_show_fee_coins below),
    charged solely by the reaper sweep, never by the lazy expiry.

    Lifecycle: BOOKED -> CANCELLED | FULFILLED (session_id set, linking the
    session that consumed the window) | EXPIRED. Expiry is LAZY — there is no
    background sweep; services/reservations.py expire_lapsed_reservations
    flips lapsed BOOKED rows (past start_at + RESERVATION_NO_SHOW_GRACE_MIN,
    or past end_at) wherever reservations are read (the session-start gate,
    the booking overlap check, every list endpoint), so a stale hold never
    blocks anyone.

    [C8] On a plug in "approval" mode a booking starts PENDING ->
    BOOKED (CPO approves) | DECLINED (CPO declines) | CANCELLED (driver
    withdraws) | EXPIRED (still pending at start_at). PENDING blocks
    overlapping bookings but never authorizes or blocks a session start.

    Design notes:
    - tenant_id is denormalized from plug -> gateway -> tenant (mirrors
      ChargingSession/SessionDispute) so CPO-scoped queries filter with one
      indexed equality, no join.
    - session_id is nullable / SET NULL: only FULFILLED rows carry one, and
      deleting a session must not erase the booking history row.
    - Overlap exclusion among BOOKED rows is app-level only, serialized by a
      SELECT ... FOR UPDATE on the plug row in the booking path (a DB-level
      exclusion constraint over tstzrange would also need btree_gist; the
      plug-lock serialization makes the app check race-free without it).
    - No relationship() back-refs on Plug/User/Tenant — call sites resolve
      via explicit select()s, matching Tariff/SessionDispute/Invoice.
    """
    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    # Half-open window [start_at, end_at) — same boundary convention as
    # Payout's settlement window, so back-to-back bookings can share an edge
    # timestamp without "overlapping".
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[ReservationStatus] = mapped_column(SQLEnum(ReservationStatus, name="reservation_status", values_callable=lambda x: [e.value for e in x]), default=ReservationStatus.BOOKED, nullable=False)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # When the reservation-start janitor first processed this booking's window
    # opening — nudged the holder that their plug is ready and force-stopped
    # any non-holder session still running on it (the walk-up overrun the
    # booking gate can't touch, since that session started legally BEFORE the
    # window). NULL until then; stamped once so the sweep is idempotent across
    # its 60 s ticks and across a restart (services/session_reaper.py
    # reap_reservation_starts_once — the follow-up the module header foretold).
    started_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # [C8] The plug's no-show fee when this booking was made (what the driver
    # was shown), and when the no-show sweep settled it (charged or skipped).
    # A request that lapses while still PENDING is stamped at expiry, so it
    # is never a fee candidate.
    no_show_fee_coins: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), server_default=text("0"), nullable=False)
    no_show_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # The hot shape: "reservations on this plug around time T" — the
        # session-start gate, the overlap check, and the per-plug schedule
        # all filter on plug_id + a start_at range.
        Index("idx_reservations_plug_start", "plug_id", "start_at"),
        # [C8] The no-show sweep's candidates: unsettled rows with a fee.
        Index(
            "idx_reservations_no_show_due",
            "start_at",
            postgresql_where=text("no_show_checked_at IS NULL AND no_show_fee_coins > 0"),
        ),
    )


# --- Plug Watches ("notify me when free") ---

class PlugWatch(Base):
    """
    A one-shot "notify me when this plug is free" subscription: a driver
    looking at an occupied/offline plug arms it via
    POST /api/plugs/{id}/watch, and when the plug next flips back to
    AVAILABLE (finalize_charging_session, or the CPO maintenance-clear path)
    services/plug_watch.py notifies every watcher through the existing
    notification pipeline (feed + Socket.io + Web Push) and DELETES their
    rows — no standing subscription, no re-ping on every later flip unless
    the driver re-arms the bell.

    Design notes:
    - UNIQUE(user_id, plug_id): arming twice is idempotent (the router
      catches the IntegrityError on a double-tap race); the leading user_id
      also serves the "which plugs is this user watching" lookup the plug
      list/detail responses make (their `watching` field).
    - idx_plug_watches_plug: the fan-out reads all watchers of one plug.
    - FKs CASCADE both ways: a watch is meaningless without its user or its
      plug, and (unlike notifications) it is transient state, not history —
      nothing to audit after either side is gone.
    - No relationship() back-refs on User/Plug: transient rows that should
      never be a lazy-loadable collection (same rationale as
      TelemetryReading/GatewayEvent).
    """
    __tablename__ = "plug_watches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "plug_id", name="uq_plug_watches_user_plug"),
        Index("idx_plug_watches_plug", "plug_id"),
    )


# --- User Favorites (discovery bundle: "star this charger") ---

class UserFavorite(Base):
    """
    A driver's standing "favorite this charger" star — styled exactly after
    PlugWatch above, EXCEPT it is not one-shot: nothing deletes the row
    automatically (unlike a watch, which self-clears when the plug flips
    available). It only goes away via DELETE /api/plugs/{id}/favorite or a
    CASCADE from either FK.

    Design notes (mirrors PlugWatch):
    - UNIQUE(user_id, plug_id): starring twice is idempotent (the router
      catches the IntegrityError on a double-tap race); the leading user_id
      also serves the "which plugs has this user favorited" lookup the plug
      list/detail responses make (their `is_favorite` field). Declared as a
      unique INDEX (not a UniqueConstraint like PlugWatch) because 0031's
      DDL is `CREATE UNIQUE INDEX` — the two must be the same object kind
      or alembic autogenerate flags drift (test_migrations.py).
    - idx_user_favorites_plug: not read yet, but the same shape as
      idx_plug_watches_plug for a future per-plug fan-out/count.
    - FKs CASCADE both ways: a favorite is meaningless without its user or
      its plug.
    - No relationship() back-refs on User/Plug: same rationale as PlugWatch
      — never a lazy-loadable collection.
    """
    __tablename__ = "user_favorites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        Index("uq_user_favorites_user_plug", "user_id", "plug_id", unique=True),
        Index("idx_user_favorites_plug", "plug_id"),
    )


class CapacityRequest(Base):
    """
    A one-shot "request capacity" when a driver's start is refused because the
    plug's circuit is at capacity (services/caps.py check_circuit_admission).
    Armed via POST /api/plugs/{id}/request-capacity; when the circuit next has
    room — a session on it ends (finalize_charging_session) or the operator
    raises the cap (PUT /api/cpo/groups) — services/capacity.py notifies every
    requester whose plug would now be admitted and DELETES their rows (one-shot,
    same contract as PlugWatch). group_id is the circuit at request time
    (denormalized, so the fan-out is a plain per-group read).

    UNIQUE(user_id, plug_id): idempotent arming. idx_capacity_requests_group:
    per-circuit fan-out. Both FKs CASCADE — transient state, not history; no
    relationship() back-refs (same rationale as PlugWatch/GatewayEvent).
    """
    __tablename__ = "capacity_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("charger_groups.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "plug_id", name="uq_capacity_requests_user_plug"),
        Index("idx_capacity_requests_group", "group_id"),
    )


# --- Queued Charge (queue a charge during an outage → auto-start on power) ---

class QueuedChargeStatus(str, enum.Enum):
    WAITING = "waiting"        # armed; the reaper auto-starts it once power returns + debounce elapses
    STARTED = "started"        # the reaper began an ACTIVE session (started_session_id links it)
    CANCELLED = "cancelled"    # withdrawn by the owner before it started
    EXPIRED = "expired"        # power never returned (TTL lapsed) or balance floor no longer met
    FAILED = "failed"          # auto-start refused (caps / plug out of service / publish failure)


class QueuedCharge(Base):
    """
    A driver's request to auto-start a charge on a plug that has NO line power
    right now but whose gateway is still online (the mains feeding the plug is
    out while the ESP32/agent runs on battery). Separate table on purpose — a
    QUEUED value is deliberately NOT added to SessionStatus (that would thread a
    new state through billing, holds, analytics, and the reaper's ACTIVE-only
    queries), exactly the lower-risk pattern Reservation / PlugWatch use. See
    docs/proposals/queued-charge-offline-plug.md.

    Lifecycle: WAITING -> STARTED (services/session_reaper.py
    reap_queued_starts_once calls services/session_start.py begin_active_session
    once the plug is powered continuously for auto_start_delay; started_session_id
    links the session) | CANCELLED (owner) | EXPIRED (TTL lapsed, or the balance
    floor no longer clears at auto-start) | FAILED (caps/plug-state/publish
    failure at auto-start). max_kwh / max_duration_seconds snapshot the driver's
    requested stop conditions so the auto-start bills exactly what a manual start
    would.

    A partial unique index over (plug_id, user_id) WHERE status = 'waiting'
    caps a driver to one LIVE queue per plug (a double-enqueue race hits the
    constraint; the endpoint pre-checks and the reaper re-checks anyway).
    tenant_id is denormalized from plug -> gateway -> tenant (mirrors
    Reservation/SessionDispute) so any CPO-scoped read is a single indexed
    equality. No relationship() back-refs — call sites resolve via explicit
    select()s, matching Reservation/PlugWatch/CapacityRequest.
    """
    __tablename__ = "queued_charges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    # Snapshot of the driver's requested stop conditions (Float kWh like
    # ChargingSession.max_kwh — an energy measurement, not money).
    max_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[QueuedChargeStatus] = mapped_column(SQLEnum(QueuedChargeStatus, name="queued_charge_status", values_callable=lambda x: [e.value for e in x]), default=QueuedChargeStatus.WAITING, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    # created_at + queue_ttl (a scheduled row: not_before + its start grace);
    # a queued charge that never starts in time EXPIRES here rather than
    # lingering (services/session_reaper.py).
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # [Scheduled start] NULL = outage queue (start when power returns). Set = a
    # scheduled start on a powered plug: the sweep never starts it before this
    # instant (routers/sessions.py queue_charge; migration 0041_queued_not_before).
    not_before: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Linked once the reaper starts the session; SET NULL keeps the queue
    # history row if the session is later deleted.
    started_session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="SET NULL"), nullable=True)
    # [Charge complete] Carried onto the session the reaper starts
    # (ChargingSession.auto_stop_when_full). Migration 0044_session_auto_stop_full.
    auto_stop_when_full: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    __table_args__ = (
        # "At most one WAITING queued charge per (driver, plug)" as a DB
        # constraint, not just app-level check-then-insert: a partial unique
        # index over rows where status = 'waiting'. Terminal rows fall outside
        # the predicate, so a driver can re-queue a plug after a prior one
        # cancels/expires — only a second simultaneously-WAITING one collides
        # (the router catches the IntegrityError and returns 409).
        Index(
            "ix_queued_charges_one_waiting_per_user_plug",
            "plug_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'waiting'"),
        ),
    )


class ChargeRoutine(Base):
    """[C5] A driver's recurring weekly charge: on each selected weekday at a
    local start time (the plug's tenant timezone; users have no zone), the
    session reaper inserts an ordinary scheduled QueuedCharge
    (services/routines.py materialize_routines). reap_queued_starts_once then
    does all admission, holds and billing, so a routine is never a second
    start path.

    weekdays is a bitmask, Monday=1 .. Sunday=64. At least one of max_kwh /
    max_duration_seconds is required (DB check + API validation): nobody is at
    the plug when it switches on, same rule as a scheduled start.
    last_materialized_date is the LOCAL date of the last occurrence handled
    (queued or skipped), stamped in the same transaction as the insert under a
    row lock, so a double tick never queues twice. last_queued_charge_id
    points at the row queued for that occurrence until its outcome is settled
    (services/routines.py settle_routines): a start resets
    consecutive_failures, an EXPIRED/FAILED row increments it, and the third
    in a row disables the routine. gate_notified records that the driver was
    told their routine is paused because queued charging is off for the plug
    (sent once, re-armed when a due occurrence sees the gate on). tenant_id is
    denormalized from plug -> gateway -> tenant like QueuedCharge. Alembic revision
    0050_charge_routines.
    """
    __tablename__ = "charge_routines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plug_id: Mapped[int] = mapped_column(Integer, ForeignKey("plugs.id", ondelete="CASCADE"), nullable=False)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    weekdays: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    max_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    auto_stop_when_full: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    last_materialized_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    gate_notified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    last_queued_charge_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("queued_charges.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "max_kwh IS NOT NULL OR max_duration_seconds IS NOT NULL",
            name="ck_charge_routines_has_limit",
        ),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name="ck_charge_routines_weekdays"),
    )


class PasswordResetToken(Base):
    """[Password reset] A single-use, time-boxed "forgot password" token.

    The raw token (secrets.token_urlsafe) is emailed to the driver and NEVER
    stored — only its SHA-256 hex digest lives here, so a DB leak does not
    hand out working reset links (same rationale as storing bcrypt hashes,
    minus the salt: the token already has ~256 bits of entropy, so a plain
    unsalted digest is fine and keeps lookup a single indexed equality).

    Lifecycle: issued by POST /api/auth/forgot-password (which first voids the
    user's outstanding unused tokens — at most one live link per user);
    consumed exactly once by POST /api/auth/reset-password, which stamps
    used_at, rewrites hashed_password, and bumps users.token_version (revoking
    every JWT). Expired/used rows are inert — no reaper needed at this
    volume. No relationship() back-refs, matching Reservation/QueuedCharge.
    """
    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # SHA-256 hex digest of the raw token (64 chars); unique so consumption is
    # a single indexed lookup and a (astronomically unlikely) digest collision
    # fails loudly at insert instead of silently crossing accounts.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # NULL = still consumable (if unexpired); set on consumption OR when a
    # newer forgot-password request supersedes this token.
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailVerificationToken(Base):
    """[Email verification] A single-use, time-boxed "verify your email" token.

    Mirrors PasswordResetToken exactly. The raw token (secrets.token_urlsafe)
    is emailed to the new signup and NEVER stored — only its SHA-256 hex digest
    lives here, so a DB leak does not hand out working verification links (same
    rationale as storing bcrypt hashes, minus the salt: the token already has
    ~256 bits of entropy, so a plain unsalted digest is fine and keeps lookup a
    single indexed equality).

    Lifecycle: minted by POST /api/auth/register (and re-minted by
    POST /api/auth/resend-verification), each of which first voids the user's
    outstanding unused tokens — at most one live link per user; consumed exactly
    once by POST /api/auth/verify-email, which stamps used_at, flips
    users.email_verified true, and bumps users.token_version (belt-and-braces).
    Expired/used rows are inert — no reaper needed at this volume. No
    relationship() back-refs, matching PasswordResetToken.
    """
    __tablename__ = "email_verification_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # SHA-256 hex digest of the raw token (64 chars); unique so consumption is
    # a single indexed lookup and a (astronomically unlikely) digest collision
    # fails loudly at insert instead of silently crossing accounts.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # NULL = still consumable (if unexpired); set on consumption OR when a
    # newer register/resend request supersedes this token.
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class RevokedSession(Base):
    """[Per-device logout] A sign-in session (the JWT `sid` claim) revoked by
    POST /api/auth/logout.

    Every token-accepting path (get_current_user, get_current_user_optional,
    socket.io connect and its re-auth) rejects a token whose sid is listed
    here, with the same treatment as a token_version mismatch. The lookup is
    a single primary-key probe and only runs for tokens that carry a sid.

    expires_at = auth_time + JWT_MAX_SESSION_DAYS + JWT_EXPIRY_DAYS (floored
    at the token's own exp): past it no token of that session can still be
    valid, so the row is useless and is pruned opportunistically after the
    next revoke. Log out everywhere does not write here; it bumps
    users.token_version, which already kills every sid. Alembic revision
    0042_revoked_sessions.
    """
    __tablename__ = "revoked_sessions"

    sid: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class ApiToken(Base):
    """[F7] A personal read-only API token (Home Assistant, evcc).

    The raw token ("amph_" + secrets.token_urlsafe(32)) is shown to the user
    once at creation and NEVER stored or logged: only its SHA-256 hex digest
    lives here (same rationale as PasswordResetToken: ~256 bits of entropy, so
    an unsalted digest is fine and lookup stays one indexed equality).
    token_prefix is a short display stub so the user can tell tokens apart.

    scope is always "read". The only endpoint that accepts a token is
    GET /api/me/meter (services/api_tokens.py get_meter_user); every other
    route authenticates through get_current_user, which only knows JWTs, so a
    token is read-only by construction. revoked_at NULL = live. Revoked by
    DELETE /api/me/tokens/{id}, log out everywhere, a password reset, a
    Google first-link takeover and account closure. last_used_at is stamped
    at most once a minute. Alembic revision 0046_api_tokens.
    """
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(16), default="read", server_default=text("'read'"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class GroupInvite(Base):
    """[C9] A CPO's email invite to one of its private charger groups.

    The raw token (secrets.token_urlsafe(32)) is mailed to the invitee and
    NEVER stored: only its SHA-256 hex digest lives here (same scheme as
    EmailVerificationToken). Single-use (accepted_at, consumed by a
    conditional UPDATE), expiring (expires_at, 7 days) and bound to `email`
    (stored lowercased): accepting needs a signed-in account whose VERIFIED
    email equals it, and creates the GroupMembership. A newer invite for the
    same group and email supersedes the older one (revoked_at). invited_by +
    created_at back the per-CPO daily send cap, created_at alone the
    platform-wide one. Alembic revision
    0054_member_price_invites.
    """
    __tablename__ = "group_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("charger_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_group_invites_inviter_created", "invited_by_user_id", "created_at"),
        Index("ix_group_invites_created_at", "created_at"),
    )


class OcppChargePoint(Base):
    """[C2] An OCPP 1.6J charge point registered with the flag-gated central
    system (services/ocpp_adapter.py, OCPP_CSMS_ENABLED, off by default).

    A charge point is backed by an ordinary Gateway row (gateway_id,
    "ocpp-<charge_point_id>") and each of its connectors by an ordinary Plug
    on that gateway (Plug.unique_id "ocpp:<charge_point_id>:<connector>"), so
    pricing, caps, groups, opening hours, reservations, holds, the ledger and
    the CPO views all apply unchanged. The backing gateway is never marked
    ONLINE: gateway_is_live() stays false for it, so the app's own start
    paths (walk-up, queued, routine) refuse its connectors and only the
    charger's own StartTransaction can begin a session there.

    password_hash is a bcrypt hash (services/auth.hash_password) of the
    per-charge-point HTTP Basic password; the clear password is shown once at
    creation and never stored or logged. vendor/model/firmware_version come
    from BootNotification. Alembic revision 0056_ocpp_charge_points.
    """
    __tablename__ = "ocpp_charge_points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    charge_point_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    gateway_id: Mapped[str] = mapped_column(String(50), ForeignKey("gateways.id", ondelete="CASCADE"), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    vendor: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    firmware_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    last_boot_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)


class OcppIdTag(Base):
    """[C2] An OCPP idTag (an RFID card UID or similar) a driver bound to
    their own account AND enabled for one operator (tenant_id). Only the
    SHA-256 hex digest is stored (tag_hash), so Authorize and
    StartTransaction resolve a tag with one indexed equality on
    (tenant_id, tag_hash) and the clear tag is never stored or logged. A tag
    is not a secret credential (the card broadcasts it), so the unsalted
    digest is a lookup key, not a password hash.

    tenant_id scopes every use: a charge point only ever resolves tags its
    own tenant was enabled for, so another operator's charger that read the
    card cannot open a billed session against it (it gets Invalid). One card
    used at several operators is one row per operator. Alembic revision
    0056_ocpp_charge_points.
    """
    __tablename__ = "ocpp_id_tags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    tag_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "tag_hash", name="uq_ocpp_id_tags_tenant_tag"),
    )


class OcppTransaction(Base):
    """[C2] The OCPP side of one ChargingSession begun by StartTransaction.
    The OCPP transactionId IS charging_sessions.id (session_id).
    meter_start_wh is the charger's absolute energy register at start, so
    MeterValues and StopTransaction feed session-relative energy into the
    existing telemetry persist path. charge_point_id scopes every later
    message: a charge point can only meter or stop its own transactions.
    Alembic revision 0056_ocpp_charge_points.
    """
    __tablename__ = "ocpp_transactions"

    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("charging_sessions.id", ondelete="CASCADE"), primary_key=True)
    charge_point_id: Mapped[int] = mapped_column(Integer, ForeignKey("ocpp_charge_points.id", ondelete="CASCADE"), nullable=False, index=True)
    connector_id: Mapped[int] = mapped_column(Integer, nullable=False)
    id_tag_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    meter_start_wh: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
