"""Authenticated browser rounds backed by the same transaction ledger as bot games."""
import math
import secrets
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_EVEN
from uuid import UUID

from aiohttp import web
from psycopg.types.json import Jsonb

import config
import database as db
import native_economy as economy


TITLES = {"crash": "Crash Rocket", "hl": "Хай-Лоу"}
RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SUITS = ("♠", "♥", "♦", "♣")
CRASH_COUNTDOWN = 3
CRASH_MAX_DURATION = math.ceil(math.log(config.CRASH_MAX_MULTIPLIER) / config.CRASH_GROWTH_PER_SECOND)


def card():
    return {"rank": secrets.randbelow(13) + 1, "suit": secrets.choice(SUITS)}


def crash_point():
    chance = secrets.randbelow(10**9) / 10**9
    if chance < config.CRASH_HOUSE_EDGE:
        return 1.0
    return min(config.CRASH_MAX_MULTIPLIER,
               math.floor((1 - config.CRASH_HOUSE_EDGE) / (1 - chance) * 100) / 100)


async def now(conn):
    cur = await conn.execute("SELECT extract(epoch from clock_timestamp()) AS value")
    return float((await cur.fetchone())["value"])


async def read(conn, owner, round_id=None, key=None):
    query = """SELECT g.*,w.kind,w.state
               FROM risegram_web_rounds w JOIN risegram_bot_games g ON g.id=w.game_id
               WHERE g.bot_account=%s"""
    args = [owner]
    if round_id is not None:
        query += " AND g.id=%s"
        args.append(round_id)
    if key is not None:
        query += " AND g.request_key=%s"
        args.append(key)
    cur = await conn.execute(query + " ORDER BY g.id DESC LIMIT 1 FOR UPDATE OF g,w", args)
    return await cur.fetchone()


def multiplier(state, timestamp):
    elapsed = max(0, timestamp - state["starts_at"])
    value = math.exp(config.CRASH_GROWTH_PER_SECOND * min(elapsed, CRASH_MAX_DURATION))
    return min(config.CRASH_MAX_MULTIPLIER, math.floor(value * 100) / 100)


def show(round_, timestamp):
    if not round_:
        return None
    state = round_["state"]
    result = {
        "id": round_["id"], "kind": round_["kind"], "currency": round_["currency"],
        "status": round_["status"], "version": state["version"], "server_time": timestamp,
        "payout": amount_text(round_["currency"], round_["payout"]),
    }
    if round_["kind"] == "crash":
        result.update(starts_at=state["starts_at"], growth=config.CRASH_GROWTH_PER_SECOND,
                      multiplier=state.get("final_multiplier", multiplier(state, timestamp)))
    else:
        result.update(multiplier=state["multiplier"], card=RANKS[state["card"]["rank"] - 1] + state["card"]["suit"],
                      can_guess_higher=state["card"]["rank"] < 13, can_guess_lower=state["card"]["rank"] > 1)
    return result


def amount_text(currency, units):
    return str(units) if currency == "stars" else format(Decimal(units).scaleb(-9).normalize(), "f")


async def finalize(conn, round_, won, factor, *, refund=False):
    currency = round_["currency"]
    if refund:
        payout = round_["stake"]
    elif won:
        scale = 1 if currency == "stars" else 10**7
        payout = int((Decimal(round_["stake"]) * Decimal(str(factor)) / scale)
                     .to_integral_value(rounding=ROUND_HALF_EVEN)) * scale
    else:
        payout = 0
    amount = amount_text(currency, payout)
    status = "refunded" if refund else "won" if won else "lost"
    await economy.settle(round_["id"], won, amount, status=status, conn=conn)
    round_.update(status=status, payout=payout)


async def save(conn, round_):
    await conn.execute("UPDATE risegram_web_rounds SET state=%s WHERE game_id=%s",
                       (Jsonb(round_["state"]), round_["id"]))


async def advance(conn, round_, timestamp, action=None, version=None):
    if round_["status"] != "active":
        return
    state = round_["state"]
    if round_["kind"] == "crash":
        factor = multiplier(state, timestamp)
        if timestamp >= state["starts_at"] and (
                factor >= state["crash_at"] or timestamp >= state["starts_at"] + CRASH_MAX_DURATION):
            state["final_multiplier"] = state["crash_at"]
            await finalize(conn, round_, False, 0)
        elif action == "cash" and version == state["version"] and timestamp >= state["starts_at"]:
            state["final_multiplier"] = factor
            await finalize(conn, round_, True, factor)
        else:
            return
    elif timestamp >= state["deadline"] or action == "cash" and version == state["version"]:
        await finalize(conn, round_, True, state["multiplier"], refund=state["version"] == 0)
    elif action in ("hi", "lo") and version == state["version"]:
        old_rank = state["card"]["rank"]
        better_ranks = 13 - old_rank if action == "hi" else old_rank - 1
        if not better_ranks:
            return
        state["card"] = card()
        new_rank = state["card"]["rank"]
        correct = new_rank > old_rank if action == "hi" else new_rank < old_rank
        if correct:
            edge = Decimal(str(config.HL_HOUSE_EDGE))
            factor = Decimal(str(state["multiplier"])) * (1 - edge) * 13 / better_ranks
            state["multiplier"] = min(config.HL_MAX_MULTIPLIER, float(factor.quantize(Decimal("0.01"), rounding=ROUND_DOWN)))
            state["deadline"] = timestamp + config.HL_IDLE_SECONDS
            if state["multiplier"] >= config.HL_MAX_MULTIPLIER:
                await finalize(conn, round_, True, state["multiplier"])
        else:
            await finalize(conn, round_, False, 0)
    else:
        return
    state["version"] += 1
    await save(conn, round_)


async def start(user, kind, currency, raw_bet, key):
    if not isinstance(kind, str) or not isinstance(currency, str) or kind not in TITLES or currency not in config.GAME_LIMITS:
        raise economy.WalletError("Выберите игру и валюту.")
    try:
        key = "web:" + str(user["tg_id"]) + ":" + UUID(key).hex
        amount = Decimal(str(raw_bet))
        lo, hi = config.GAME_LIMITS[currency]
        fraction = Decimal("1") if currency == "stars" else Decimal("0.01")
        if not amount.is_finite() or not Decimal(str(lo)) <= amount <= Decimal(str(hi)) or amount % fraction:
            raise ValueError
        stake = economy.units(currency, amount)
        max_factor = config.CRASH_MAX_MULTIPLIER if kind == "crash" else config.HL_MAX_MULTIPLIER
        if stake > (2**63 - 1) // int(max_factor):
            raise ValueError
    except (ValueError, TypeError, AttributeError, InvalidOperation):
        raise economy.WalletError("Укажите допустимую ставку.") from None
    native_id = await economy.account(user)
    owner = user["tg_id"]
    async with economy.transaction() as conn:
        # Serialize starts even when both requests arrive before a round exists.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"web-game:{owner}",))
        timestamp = await now(conn)
        previous = await read(conn, owner, key=key)
        if previous:
            if (previous["kind"], previous["currency"], previous["stake"]) != (kind, currency, stake):
                raise economy.WalletError("Параметры ставки изменились.")
            await advance(conn, previous, timestamp)
            return show(previous, timestamp)
        previous = await read(conn, owner)
        if previous:
            await advance(conn, previous, timestamp)
        result = await conn.execute(
            """INSERT INTO risegram_bot_games
               (user_id,bot_account,request_key,currency,stake,game,status,instance)
               VALUES(%s,%s,%s,%s,%s,%s,'active','web') ON CONFLICT DO NOTHING RETURNING id""",
            (native_id, owner, key, currency, stake, TITLES[kind]),
        )
        new_round = await result.fetchone()
        if not new_round:
            return show(previous, timestamp) if previous and previous["status"] == "active" else None
        await economy.post(conn, "bet:" + key, [(native_id, currency, -stake)], "Ставка · " + TITLES[kind])
        timestamp = await now(conn)
        state = {"version": 0}
        if kind == "crash":
            state.update(starts_at=timestamp + CRASH_COUNTDOWN, crash_at=crash_point())
        else:
            state.update(card=card(), multiplier=1.0, deadline=timestamp + config.HL_IDLE_SECONDS)
        # Store the settlement deadline independently so abandoned rounds can be closed.
        await conn.execute(
            "INSERT INTO risegram_web_rounds(game_id,kind,state) VALUES(%s,%s,%s)",
            (new_round["id"], kind, Jsonb(state)),
        )
        return show({**new_round, "kind": kind, "currency": currency, "state": state,
                     "status": "active", "payout": 0}, timestamp)


async def maintain(conn):
    cur = await conn.execute(
        """SELECT g.*,w.kind,w.state FROM risegram_web_rounds w
           JOIN risegram_bot_games g ON g.id=w.game_id WHERE g.status='active'
           AND CASE w.kind
               WHEN 'crash' THEN (w.state->>'starts_at')::double precision +
                   ln((w.state->>'crash_at')::double precision)/%s + 0.05
               ELSE (w.state->>'deadline')::double precision
               END <= extract(epoch from clock_timestamp())
           LIMIT 100 FOR UPDATE OF g,w SKIP LOCKED""",
        (config.CRASH_GROWTH_PER_SECOND,),
    )
    for round_ in await cur.fetchall():
        await advance(conn, round_, await now(conn))


async def handle(request):
    from api import _current_user, _json

    user = await _current_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    if not await db.is_feature_on("games"):
        return web.json_response({"ok": False, "error": "Игры временно закрыты."}, status=403)
    try:
        if request.method == "POST" and "round_id" not in request.match_info:
            data = await _json(request)
            result = await start(user, data.get("kind"), data.get("currency"), data.get("bet"),
                                 request.headers.get("Idempotency-Key"))
            if result is None:
                raise economy.WalletError("У вас уже идёт игра.")
        else:
            action = version = round_id = None
            if request.method == "POST":
                data = await _json(request)
                action, version = data.get("action"), data.get("version")
                round_id = int(request.match_info["round_id"])
                if action not in ("cash", "hi", "lo") or type(version) is not int or not 0 < round_id < 2**63:
                    raise economy.WalletError("Неверный ход.")
            async with economy.transaction() as conn:
                round_ = await read(conn, user["tg_id"], round_id)
                if round_id is not None and round_ is None:
                    return web.json_response({"ok": False, "error": "Игра не найдена."}, status=404)
                timestamp = await now(conn)
                if round_:
                    await advance(conn, round_, timestamp, action, version)
                result = show(round_, timestamp)
        return web.json_response({"ok": True, "round": result}, headers={"Cache-Control": "no-store"})
    except economy.WalletError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=409)


def install(app):
    app.router.add_get("/api/games/round", handle)
    app.router.add_post("/api/games/round", handle)
    app.router.add_post("/api/games/round/{round_id:[0-9]+}", handle)
