"""Opt-in trade coordinator. Not registered as an API or run at startup."""
from dataclasses import dataclass
from uuid import UUID

from psycopg.types.json import Jsonb

_MAX = 2**63 - 1


class TradeError(ValueError):
    """An offer is invalid, stale or no longer actionable."""


def _int(value, minimum=1, maximum=_MAX):
    if type(value) is not int or not minimum <= value <= maximum:
        raise TradeError("invalid integer")
    return value


def _uuid(value):
    if not isinstance(value, UUID):
        raise TradeError("trade ID must be a UUID")
    return value


@dataclass(frozen=True)
class GiftRef:
    unique_id: int
    owner_message_id: int

    def __post_init__(self):
        _int(self.unique_id)
        _int(self.owner_message_id, maximum=2**31 - 1)

    def as_json(self):
        return [self.unique_id, self.owner_message_id]


@dataclass(frozen=True)
class Terms:
    offered: tuple
    requested: tuple
    # Positive pays initiator -> recipient, negative pays recipient -> initiator.
    gram_units: int = 0

    def __post_init__(self):
        for side in (self.offered, self.requested):
            if type(side) is not tuple or len(side) > 20:
                raise TradeError("invalid gift list")
            if any(type(gift) is not GiftRef for gift in side):
                raise TradeError("each gift needs its current ownership reference")
        all_gifts = self.offered + self.requested
        if not all_gifts or len({gift.unique_id for gift in all_gifts}) != len(all_gifts):
            raise TradeError("missing or duplicate gift")
        _int(self.gram_units, -_MAX)
        # Each side must contribute something; no accidental one-sided gifts.
        if (not self.offered and self.gram_units <= 0) or (not self.requested and self.gram_units >= 0):
            raise TradeError("each party must contribute")


async def setup(conn):
    """Install only in the PostgreSQL database where settlement will run."""
    async with conn.transaction():
        await conn.execute("""CREATE TABLE IF NOT EXISTS flygram_trades(
            id uuid PRIMARY KEY, initiator bigint NOT NULL CHECK(initiator>0),
            recipient bigint NOT NULL CHECK(recipient>0 AND initiator<>recipient),
            revision integer NOT NULL DEFAULT 1 CHECK(revision>0),
            initiator_approved boolean NOT NULL DEFAULT false,
            recipient_approved boolean NOT NULL DEFAULT false,
            state text NOT NULL DEFAULT 'open' CHECK(state IN ('open','completed','cancelled')),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CHECK (state <> 'completed' OR (initiator_approved AND recipient_approved))
        )""")
        await conn.execute("""CREATE TABLE IF NOT EXISTS flygram_trade_revisions(
            trade_id uuid NOT NULL REFERENCES flygram_trades(id),
            revision integer NOT NULL CHECK(revision>0), editor bigint NOT NULL CHECK(editor>0),
            offered jsonb NOT NULL, requested jsonb NOT NULL, gram_units bigint NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(trade_id,revision)
        )""")
        await conn.execute("""CREATE INDEX IF NOT EXISTS flygram_trades_initiator_history
            ON flygram_trades(initiator, updated_at DESC, id DESC)""")
        await conn.execute("""CREATE INDEX IF NOT EXISTS flygram_trades_recipient_history
            ON flygram_trades(recipient, updated_at DESC, id DESC)""")


class Trades:
    """Use an AsyncConnection with dict_row. Actor must come from verified session."""

    def __init__(self, conn, settle):
        self.conn = conn
        # settle(conn, trade_id, revision, initiator, recipient, terms): must validate both
        # accounts and all native gift eligibility and lock/update assets on this very
        # connection (zero commits, external calls, or separate stores). Any error raises.
        self.settle = settle

    async def _one(self, query, args):
        return await (await self.conn.execute(query, args)).fetchone()

    async def _locked(self, trade_id, actor):
        row = await self._one("""SELECT * FROM flygram_trades WHERE id=%s
            AND (initiator=%s OR recipient=%s) FOR UPDATE""", (_uuid(trade_id), _int(actor), actor))
        if row is None:
            raise TradeError("trade not found")
        return row

    @staticmethod
    def _revision(row, expected):
        if row["revision"] != _int(expected, maximum=2**31 - 1):
            raise TradeError("offer changed")

    async def _read_terms(self, trade_id, revision):
        row = await self._one("""SELECT offered,requested,gram_units FROM flygram_trade_revisions
            WHERE trade_id=%s AND revision=%s""", (trade_id, revision))
        if row is None:
            raise RuntimeError("missing trade revision")
        return Terms(tuple(GiftRef(*ref) for ref in row["offered"]),
                     tuple(GiftRef(*ref) for ref in row["requested"]), row["gram_units"])

    async def _insert_revision(self, trade_id, revision, actor, terms):
        await self.conn.execute("""INSERT INTO flygram_trade_revisions
            (trade_id,revision,editor,offered,requested,gram_units) VALUES(%s,%s,%s,%s,%s,%s)""",
            (trade_id, revision, actor, Jsonb([gift.as_json() for gift in terms.offered]),
             Jsonb([gift.as_json() for gift in terms.requested]), terms.gram_units))

    async def create(self, trade_id, actor, recipient, terms):
        _uuid(trade_id)
        _int(actor)
        _int(recipient)
        if actor == recipient or not isinstance(terms, Terms):
            raise TradeError("invalid trade")
        async with self.conn.transaction():
            row = await self._one("""INSERT INTO flygram_trades(id,initiator,recipient)
                VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *""", (trade_id, actor, recipient))
            if row is not None:
                await self._insert_revision(trade_id, 1, actor, terms)
                return row
            row = await self._locked(trade_id, actor)
            if row["initiator"] != actor or row["recipient"] != recipient or (
                await self._read_terms(trade_id, 1) != terms
            ):
                raise TradeError("trade ID already used")
            return row

    async def revise(self, trade_id, actor, revision, terms):
        if not isinstance(terms, Terms):
            raise TradeError("invalid terms")
        async with self.conn.transaction():
            row = await self._locked(trade_id, actor)
            self._revision(row, revision)
            if row["state"] != "open":
                raise TradeError("trade is closed")
            if await self._read_terms(trade_id, revision) == terms:
                return row
            await self._insert_revision(trade_id, revision + 1, actor, terms)
            return await self._one("""UPDATE flygram_trades SET revision=revision+1,
                initiator_approved=false, recipient_approved=false, updated_at=now()
                WHERE id=%s RETURNING *""", (trade_id,))

    async def approve(self, trade_id, actor, revision):
        async with self.conn.transaction():
            row = await self._locked(trade_id, actor)
            self._revision(row, revision)
            if row["state"] == "completed":
                return row  # idempotent; never re-run settlement
            if row["state"] != "open":
                raise TradeError("trade is closed")
            initiator_ok = row["initiator_approved"] or actor == row["initiator"]
            recipient_ok = row["recipient_approved"] or actor == row["recipient"]
            if initiator_ok and recipient_ok:
                if self.settle is None:
                    raise TradeError("trade settlement not configured")
                await self.settle(self.conn, trade_id, revision, row["initiator"], row["recipient"],
                                  await self._read_terms(trade_id, revision))
            return await self._one("""UPDATE flygram_trades SET initiator_approved=%s,
                recipient_approved=%s,state=%s,updated_at=now() WHERE id=%s RETURNING *""",
                (initiator_ok, recipient_ok, "completed" if initiator_ok and recipient_ok else "open", trade_id))

    async def cancel(self, trade_id, actor, revision):
        async with self.conn.transaction():
            row = await self._locked(trade_id, actor)
            self._revision(row, revision)
            if row["state"] == "cancelled":
                return row
            if row["state"] != "open":
                raise TradeError("trade is closed")
            return await self._one("""UPDATE flygram_trades SET state='cancelled',
                initiator_approved=false,recipient_approved=false,updated_at=now()
                WHERE id=%s RETURNING *""", (trade_id,))

    async def get(self, trade_id, actor):
        async with self.conn.transaction():
            row = await self._locked(trade_id, actor)
            return row, await self._read_terms(row["id"], row["revision"])

    async def history(self, actor, *, limit=25, before=None):
        _int(actor)
        _int(limit, maximum=100)
        if before is not None and (not isinstance(before, tuple) or len(before) != 2):
            raise TradeError("invalid history cursor")
        cursor = "" if before is None else "AND (t.updated_at,t.id)<(%s,%s)"
        if before is not None:
            _uuid(before[1])
        args = (actor, actor) + (() if before is None else tuple(before)) + (limit,)
        async with self.conn.transaction():
            return await (await self.conn.execute("""SELECT t.*,r.offered,r.requested,r.gram_units
                FROM flygram_trades t JOIN flygram_trade_revisions r ON r.trade_id=t.id AND r.revision=t.revision
                WHERE (t.initiator=%s OR t.recipient=%s) AND t.state='completed'
                """ + cursor + " ORDER BY t.updated_at DESC,t.id DESC LIMIT %s", args)).fetchall()
