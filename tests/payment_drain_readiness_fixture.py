"""Synthetic-only old bot drain readiness instrument; not an activation API."""
from dataclasses import asdict, dataclass, fields
import hashlib
import json
import re
import sqlite3


@dataclass(frozen=True)
class Generation:
    telegram_bot_id: int
    old_bot_revision: str
    sqlite_generation: str
    native_ledger_generation: str

    def valid(self):
        return type(self.telegram_bot_id) is int and self.telegram_bot_id > 0 and all(
            isinstance(ref, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", ref)
            for ref in (self.old_bot_revision, self.sqlite_generation, self.native_ledger_generation)
        )


@dataclass(frozen=True)
class OldSQLiteCounts:
    unsettled_purchases: int
    unsettled_wallet_jobs: int
    waiting_game_results: int
    unsettled_market_finalizations: int


def synthetic_sqlite_counts(conn: sqlite3.Connection) -> OldSQLiteCounts:
    """Read only a throwaway in-memory DB; never accepts an old file/DSN."""
    attached = conn.execute("PRAGMA database_list").fetchall()
    if not attached or any(schema not in ("main", "temp") or filename for _, schema, filename in attached):
        raise ValueError("only disposable in-memory sqlite fixtures may be opened here")
    totals = conn.execute("""
        SELECT
          (SELECT count(*) FROM purchases WHERE status IS NULL OR status NOT IN ('done','refunded')),
          (SELECT count(*) FROM native_wallet_jobs WHERE status IS NULL OR status NOT IN ('done','declined')),
          (SELECT count(*) FROM native_game_results),
          (SELECT count(*) FROM market_listings WHERE status IS NULL OR status NOT IN ('active','sold','cancelled'))
    """).fetchone()
    return OldSQLiteCounts(*totals)


@dataclass(frozen=True)
class Observation:
    generation: Generation
    fence_id: str
    captured_unix: int
    sqlite: OldSQLiteCounts
    unsettled_native_settlements: int | None
    unknown_platform_charges: int | None
    unclosed_accepted_checkouts: int | None
    pending_provider_updates: int | None
    max_seen_old_update: int | None
    paid_event_sequence: int | None
    invoice_fenced: bool
    precheckout_fenced_for_all: bool
    accepted_checkout_coverage_proven: bool
    platform_receipts_reconciled: bool
    old_consumer_count: int


@dataclass(frozen=True)
class Review:
    blockers: tuple[str, ...]
    evidence_digest: str | None


def review_readiness(expected: Generation, fence_id: str, fence_unix: int,
                     before: Observation, sealed: Observation, now_unix: int) -> Review:
    """An immutable case file for approval, never a permit to advance offsets."""
    if (
        not expected.valid() or type(fence_unix) is not int or type(now_unix) is not int
        or not isinstance(fence_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", fence_id)
        or any(not isinstance(obs, Observation) or obs.generation != expected or obs.fence_id != fence_id
               for obs in (before, sealed))
    ):
        return Review(("generation_or_fence_unconfirmed",), None)
    if (type(before.captured_unix) is not int or type(sealed.captured_unix) is not int
            or not (0 < fence_unix <= before.captured_unix < sealed.captured_unix <= now_unix)
            or sealed.captured_unix - before.captured_unix < 60
            or now_unix - sealed.captured_unix > 120):
        return Review(("observation_window_unconfirmed",), None)

    blockers = []
    for candidate, name, consumers in ((before, "draining", 1), (sealed, "sealed", 0)):
        if type(candidate.old_consumer_count) is not int or candidate.old_consumer_count != consumers:
            blockers.append(name + ":consumer_not_proven")
        for attr in (
            "invoice_fenced", "precheckout_fenced_for_all",
            "accepted_checkout_coverage_proven", "platform_receipts_reconciled",
        ):
            if getattr(candidate, attr) is not True:
                blockers.append(name + ":" + attr)
        for attr in (
            "unsettled_native_settlements", "unknown_platform_charges",
            "unclosed_accepted_checkouts", "pending_provider_updates",
        ):
            value = getattr(candidate, attr)
            if type(value) is not int or value != 0:
                blockers.append(name + ":" + attr)
        if not isinstance(candidate.sqlite, OldSQLiteCounts):
            blockers.append(name + ":sqlite_counts_unavailable")
        else:
            for field in fields(candidate.sqlite):
                count = getattr(candidate.sqlite, field.name)
                if type(count) is not int or count != 0:
                    blockers.append(name + ":" + field.name)

    for sequence in ("max_seen_old_update", "paid_event_sequence"):
        first, final = getattr(before, sequence), getattr(sealed, sequence)
        if type(first) is not int or type(final) is not int or first < 0 or first != final:
            blockers.append("late_or_unknown:" + sequence)

    if blockers:
        return Review(tuple(blockers), None)
    # Digest is only a stable fingerprint of sanitized evidence, not a signature
    # or evidence source, and cannot activate polling or advance an offset.
    record = {"version": 1, "generation": asdict(expected), "fence": fence_id,
              "fence_unix": fence_unix, "draining": asdict(before), "sealed": asdict(sealed)}
    encoded = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    return Review((), hashlib.sha256(encoded).hexdigest())
