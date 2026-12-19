"""QA-only typed drop lifecycle; no public HTTP or deep-link write handler.

Only a trusted native gateway may construct NativePrincipal. That gateway does
not exist in production: wire it using the real MTProto identity/session once a
separately reviewed typed RPC and an owner crosswalk are available.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from types import MappingProxyType

import config
import gift_drops as gifts
import native_admin_queue_summary as queues
import native_admin_support_metadata as ticket_metadata

_ID_MAX = 2**63 - 1
_SESSION = re.compile(r"[A-Za-z0-9_-]{16,96}\Z")
_INTENT = re.compile(r"[A-Za-z0-9_-]{35,64}\Z")
_DEPENDENCY_OFF = "Native drop writes are not available"


class VisibilityDenied(RuntimeError):
    pass


class VisibilityConflict(RuntimeError):
    pass


@dataclass(frozen=True)
class NativePrincipal:
    # Only request context can supply these fields. Do not deserialize them
    # from a client body, username/phone binding, query or generic headers.
    user_id: int
    session_reference: str


@dataclass(frozen=True)
class OwnerBinding:
    telegram_chat_id: int
    local_account_id: int


@dataclass(frozen=True)
class Intent:
    actor: NativePrincipal
    owner: OwnerBinding
    before: dict
    enabled: bool
    until: float


def _positive(raw):
    return type(raw) is int and 0 < raw <= _ID_MAX


class NativeDropVisibility:
    def __init__(self, *, path, exact_owner_bindings, session_is_live, clock=time.monotonic,
                 queue_view_is_granted=None):
        # A verified, exact two-ID crosswalk, not a mapping from current
        # phone/username or from one database's integer IDs to another's.
        if (len(exact_owner_bindings) != 2 or
                any(not _positive(nid) or not isinstance(v, OwnerBinding) or not _positive(v.telegram_chat_id)
                    or not _positive(v.local_account_id) for nid, v in exact_owner_bindings.items())
                or len({v.telegram_chat_id for v in exact_owner_bindings.values()}) != 2
                or len({v.local_account_id for v in exact_owner_bindings.values()}) != 2):
            raise VisibilityDenied(_DEPENDENCY_OFF)
        self._path = Path(path).resolve()
        self._bindings = MappingProxyType(dict(exact_owner_bindings))
        self._live = session_is_live
        self._clock = clock
        self._queue_grant = queue_view_is_granted or (lambda _actor, _scope: False)
        self._intents = {}
        self._lock = threading.Lock()

    def _connect(self, write=False):
        uri = self._path.as_uri() + ("?mode=rw" if write else "?mode=ro")
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _owner(self, conn, actor):
        if (not isinstance(actor, NativePrincipal) or not _positive(actor.user_id)
                or not isinstance(actor.session_reference, str) or not _SESSION.fullmatch(actor.session_reference)
                or actor.user_id not in self._bindings or self._live(actor) is not True):
            raise VisibilityDenied(_DEPENDENCY_OFF)
        owner = self._bindings[actor.user_id]
        if not config.is_owner_telegram(owner.telegram_chat_id):
            raise VisibilityDenied(_DEPENDENCY_OFF)
        # Separate exact operator-provisioned attestation. The phone-derived
        # verified_peer_links table is branding evidence, not owner authority.
        try:
            attested = conn.execute("""SELECT 1 FROM flygram_native_admin_owner_attestations
                WHERE native_user_id=? AND telegram_chat_id=? AND local_account_id=? AND enabled=1""",
                (actor.user_id, owner.telegram_chat_id, owner.local_account_id)).fetchone()
        except sqlite3.OperationalError:
            raise VisibilityDenied(_DEPENDENCY_OFF) from None
        if attested is None:
            raise VisibilityDenied(_DEPENDENCY_OFF)
        # Current verified primary bot link, not an integer alias. Refuse if
        # the owner's web session has switched to a different active account.
        row = conn.execute("""SELECT u.banned FROM users u JOIN telegram_links l ON l.tg_id=u.tg_id
            WHERE l.telegram_chat_id=? AND u.tg_id=?""",
            (owner.telegram_chat_id, owner.local_account_id)).fetchone()
        active = conn.execute("SELECT tg_id FROM telegram_active_accounts WHERE telegram_chat_id=?",
                              (owner.telegram_chat_id,)).fetchone()
        if row is None or row["banned"] != 0 or (active and active["tg_id"] != owner.local_account_id):
            raise VisibilityDenied(_DEPENDENCY_OFF)
        return owner

    @staticmethod
    def _snapshot(conn, drop_id):
        row = conn.execute("""SELECT d.id AS drop_id,d.gift_id AS collection_id,
            d.price_stars,d.supply,d.sold,d.starts_at,d.ends_at,d.enabled,d.visibility_version,d.can_upgrade,
            c.title,c.active AS collection_active
            FROM rg_gift_drops d JOIN rg_gift_catalog c ON c.gift_id=d.gift_id WHERE d.id=?""",
            (drop_id,)).fetchone()
        if row is None:
            raise VisibilityConflict("The authoritative draft was not found")
        snapshot = dict(row)
        if snapshot["enabled"] not in (0, 1) or not 0 <= snapshot["visibility_version"] < _ID_MAX:
            raise VisibilityConflict("The authoritative draft has invalid state")
        snapshot["enabled"] = bool(snapshot["enabled"])
        return snapshot

    def queue_summary(self, actor, *, scope):
        read = {"support_summary": queues.support_summary,
                "moderation_summary": queues.moderation_summary}.get(scope)
        if read is None:
            raise VisibilityDenied(_DEPENDENCY_OFF)
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            self._owner(conn, actor)
            if self._queue_grant(actor, scope) is not True or not queues.summary_schema_ready(conn, scope):
                raise VisibilityDenied(_DEPENDENCY_OFF)
            return read(conn)
        finally:
            conn.close()

    def support_open_tickets(self, actor, *, before_id=None):
        if before_id is not None and not _positive(before_id):
            raise VisibilityDenied(_DEPENDENCY_OFF)
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            self._owner(conn, actor)
            if self._queue_grant(actor, "support_metadata") is not True or not ticket_metadata.schema_ready(conn):
                raise VisibilityDenied(_DEPENDENCY_OFF)
            return ticket_metadata.open_page(conn, before_id)
        finally:
            conn.close()

    def support_ticket_metadata(self, actor, *, ticket_id):
        if not _positive(ticket_id):
            raise VisibilityDenied(_DEPENDENCY_OFF)
        conn = self._connect(write=True)
        try:
            # Serialize the authorization check, safe projection and audit.
            # The only write is to a dedicated read-audit table in the QA DB.
            conn.execute("BEGIN IMMEDIATE")
            self._owner(conn, actor)
            if self._queue_grant(actor, "support_metadata") is not True or not ticket_metadata.schema_ready(conn):
                raise VisibilityDenied(_DEPENDENCY_OFF)
            result = ticket_metadata.open_detail(conn, ticket_id)
            if result is None:
                raise VisibilityDenied(_DEPENDENCY_OFF)
            conn.execute("""INSERT INTO flygram_native_support_metadata_audit (native_user_id,ticket_id,accessed_at)
                VALUES(?,?,?)""", (actor.user_id, ticket_id, gifts.utc_now()))
            conn.commit()
            return result
        finally:
            conn.close()

    def check_ready(self, actor):
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            self._owner(conn, actor)
            # Resolve scopes independently; a missing queue schema must never
            # imply an empty queue or affect the other view's capability.
            try:
                conn.execute("SELECT visibility_version FROM rg_gift_drops LIMIT 0")
                conn.execute("SELECT intent_id FROM rg_gift_visibility_audit LIMIT 0")
                drop_ready = True
            except sqlite3.DatabaseError:
                drop_ready = False
            return {"can_read_authoritative_drops": drop_ready, "can_change_drop_visibility": drop_ready,
                    "can_read_support_ticket_metadata": self._queue_grant(actor, "support_metadata") is True
                    and ticket_metadata.schema_ready(conn),
                    "can_read_support_summary": self._queue_grant(actor, "support_summary") is True
                    and queues.summary_schema_ready(conn, "support_summary"),
                    "can_read_moderation_summary": self._queue_grant(actor, "moderation_summary") is True
                    and queues.summary_schema_ready(conn, "moderation_summary")}
        finally:
            conn.close()

    def list_drafts(self, actor, *, before_id=None):
        """Bounded read of the web admin's authoritative draft store."""
        if before_id is not None and not _positive(before_id):
            raise VisibilityConflict("A valid draft cursor is required")
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            self._owner(conn, actor)
            candidates = conn.execute("""SELECT d.id FROM rg_gift_drops d
                JOIN rg_gift_catalog c ON c.gift_id=d.gift_id
                WHERE (? IS NULL OR d.id<?) AND d.id>0 ORDER BY d.id DESC LIMIT 21""",
                (before_id, before_id)).fetchall()
            items = []
            for row in candidates[:20]:
                ident = row["id"]
                snap = self._snapshot(conn, ident)
                held = gifts._drop_visibility_hold(conn, ident)
                items.append(dict(drop_id=str(ident), title=str(snap["title"])[:120],
                                  enabled=snap["enabled"], price_stars=snap["price_stars"],
                                  remaining=max(0, snap["supply"]-snap["sold"]),
                                  can_change=not held and (snap["enabled"] or snap["collection_active"] == 1)))
            return {"items": items, "next_cursor": items[-1]["drop_id"] if len(candidates) == 21 else None,
                    "source": "bot_sqlite"}
        finally:
            conn.close()

    def draft_details(self, actor, *, drop_id):
        if not _positive(drop_id):
            raise VisibilityConflict("An exact SQLite draft is required")
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            self._owner(conn, actor)
            snap = self._snapshot(conn, drop_id)
            return dict(source="bot_sqlite", drop_id=str(drop_id), title=str(snap["title"])[:120],
                        enabled=snap["enabled"], price_stars=snap["price_stars"], sold=snap["sold"],
                        supply=snap["supply"], can_upgrade=snap["can_upgrade"] == 1,
                        starts_at=snap["starts_at"], ends_at=snap["ends_at"])
        finally:
            conn.close()

    def prepare(self, actor, *, drop_id, enabled):
        if not _positive(drop_id) or type(enabled) is not bool:
            raise VisibilityConflict("An exact SQLite draft and desired boolean are required")
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            owner = self._owner(conn, actor)
            before = self._snapshot(conn, drop_id)
            if before["enabled"] == enabled:
                raise VisibilityConflict("The draft already has the requested visibility")
            if (enabled and before["collection_active"] != 1) or gifts._drop_visibility_hold(conn, drop_id):
                raise VisibilityConflict("This draft cannot change visibility under the current catalog policy")
        finally:
            conn.close()
        now = self._clock()
        key = secrets.token_urlsafe(32)
        with self._lock:
            self._intents = {k: v for k, v in self._intents.items() if v.until > now}
            if len(self._intents) >= 128:
                raise VisibilityConflict("Too many pending confirmations")
            self._intents[key] = Intent(actor, owner, before, enabled, now + 90)
        return {"confirmation_id": key, "drop": dict(before), "enabled_after": enabled, "expires_in": 90}

    @staticmethod
    def _receipt(row):
        return {"drop_id": row["drop_id"], "enabled": bool(row["enabled_after"]),
                "version": row["version_after"], "source": "bot_sqlite", "native_publication": "pending"}

    def confirm(self, actor, *, confirmation_id):
        if not isinstance(confirmation_id, str) or not _INTENT.fullmatch(confirmation_id):
            raise VisibilityConflict("A current confirmation is required")
        conn = self._connect(write=True)
        try:
            conn.execute("BEGIN IMMEDIATE")
            owner = self._owner(conn, actor)
            receipt = conn.execute("SELECT * FROM rg_gift_visibility_audit WHERE intent_id=?",
                                   (confirmation_id,)).fetchone()
            if receipt is not None:
                if (receipt["native_user_id"], receipt["local_owner_chat_id"], receipt["local_account_id"],
                    receipt["session_reference"]) != (actor.user_id, owner.telegram_chat_id, owner.local_account_id,
                                                       actor.session_reference):
                    raise VisibilityDenied(_DEPENDENCY_OFF)
                return self._receipt(receipt)
            with self._lock:
                intent = self._intents.get(confirmation_id)
            if intent is None or intent.until <= self._clock():
                raise VisibilityConflict("The preview expired; open the selected draft again")
            if intent.actor != actor or intent.owner != owner:
                raise VisibilityDenied(_DEPENDENCY_OFF)
            original = intent.before
            current = self._snapshot(conn, original["drop_id"])
            if current != original:
                raise VisibilityConflict("The draft changed; review its latest details")
            if (intent.enabled and current["collection_active"] != 1) or not gifts._set_drop_visibility_tx(
                conn, current["drop_id"], intent.enabled, current["visibility_version"]
            ):
                raise VisibilityConflict("Catalog policy or draft state changed; no write was applied")
            conn.execute("""INSERT INTO rg_gift_visibility_audit(
                intent_id,drop_id,native_user_id,local_owner_chat_id,local_account_id,session_reference,
                enabled_before,enabled_after,version_after,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (confirmation_id, original["drop_id"], actor.user_id, owner.telegram_chat_id, owner.local_account_id,
                 actor.session_reference, int(original["enabled"]), int(intent.enabled), current["visibility_version"] + 1,
                 gifts.utc_now()))
            receipt = conn.execute("SELECT * FROM rg_gift_visibility_audit WHERE intent_id=?",
                                   (confirmation_id,)).fetchone()
            conn.commit()
        finally:
            conn.close()
        with self._lock:
            self._intents.pop(confirmation_id, None)
        return self._receipt(receipt)
