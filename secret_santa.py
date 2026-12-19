"""Persistent, local Secret Santa state. Does not touch FlyGram balances."""
from __future__ import annotations

import random
import sqlite3
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS santa_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    organizer_id INTEGER NOT NULL,
    budget INTEGER NOT NULL CHECK (budget > 0),
    draw_at INTEGER NOT NULL,
    deadline INTEGER NOT NULL CHECK (deadline > draw_at),
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','drawn','cancelled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS santa_one_open ON santa_event(group_id) WHERE state='open';
CREATE TABLE IF NOT EXISTS santa_opt_in (user_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS santa_entry (
    event_id INTEGER NOT NULL REFERENCES santa_event(id), user_id INTEGER NOT NULL,
    PRIMARY KEY(event_id,user_id)
);
CREATE TABLE IF NOT EXISTS santa_pair (
    event_id INTEGER NOT NULL REFERENCES santa_event(id), giver_id INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL CHECK (recipient_id <> giver_id),
    PRIMARY KEY(event_id,giver_id), UNIQUE(event_id,recipient_id)
);
CREATE TABLE IF NOT EXISTS santa_notice (
    event_id INTEGER NOT NULL REFERENCES santa_event(id), user_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('assignment','reminder')),
    due INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','claimed','sent','unknown')),
    PRIMARY KEY(event_id,user_id,kind)
);
"""


class SantaError(Exception):
    """A safe user-facing action error."""


def pairs_for(ids, rng=None):
    """Uniform derangement: rejection sampling, no special handling by identity."""
    participants = sorted(set(ids))
    if len(participants) < 2:
        raise SantaError("Нужно хотя бы два участника.")
    rng = random.SystemRandom() if rng is None else rng
    recipients = participants.copy()
    while True:
        rng.shuffle(recipients)
        if all(giver != recipient for giver, recipient in zip(participants, recipients)):
            return dict(zip(participants, recipients))


class SantaStore:
    MAX_PARTICIPANTS = 100

    def __init__(self, path):
        self.path = path

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def setup(self):
        with self._db() as conn:
            conn.executescript(SCHEMA)

    def opt_in(self, user):
        with self._db() as conn:
            conn.execute("INSERT OR IGNORE INTO santa_opt_in VALUES (?)", (user,))

    def opt_out(self, user):
        with self._db() as conn:
            conn.execute("DELETE FROM santa_opt_in WHERE user_id=?", (user,))
            conn.execute("""DELETE FROM santa_entry WHERE user_id=? AND event_id IN
                (SELECT id FROM santa_event WHERE state='open')""", (user,))
            # Mark the current queued reminders/assignments suppressed permanently;
            # opting in later does not resurrect these deliveries.
            conn.execute("UPDATE santa_notice SET state='unknown' WHERE user_id=? AND state='queued'", (user,))

    def create(self, group, organizer, budget, draw_at, deadline, now=None):
        now = int(time.time()) if now is None else now
        if not (group < 0 and organizer > 0 and 0 < budget <= 1_000_000
                and now < draw_at < deadline <= now + 180 * 86400):
            raise SantaError("Проверьте бюджет и даты: 1–1 000 000 GRAM, не дальше 180 дней.")
        with self._db() as conn:
            conn.execute("UPDATE santa_event SET state='cancelled' WHERE group_id=? AND state='open' AND deadline<=?", (group, now))
            if conn.execute("SELECT 1 FROM santa_event WHERE group_id=? AND deadline>? AND state IN ('open','drawn')", (group, now)).fetchone():
                raise SantaError("В группе уже есть мероприятие.")
            return conn.execute("INSERT INTO santa_event(group_id,organizer_id,budget,draw_at,deadline) VALUES (?,?,?,?,?)",
                                (group, organizer, budget, draw_at, deadline)).lastrowid

    @staticmethod
    def _open(conn, group):
        event = conn.execute("SELECT * FROM santa_event WHERE group_id=? AND state='open'", (group,)).fetchone()
        if event is None:
            raise SantaError("В группе нет открытого мероприятия.")
        return event

    def join(self, group, user, now=None):
        now = int(time.time()) if now is None else now
        with self._db() as conn:
            event = self._open(conn, group)
            if now >= event["draw_at"]:
                raise SantaError("Запись уже закрыта.")
            if not conn.execute("SELECT 1 FROM santa_opt_in WHERE user_id=?", (user,)).fetchone():
                raise SantaError("Сначала отправьте /santa_ready боту в личном чате.")
            if conn.execute("SELECT 1 FROM santa_entry WHERE event_id=? AND user_id=?", (event["id"], user)).fetchone():
                return False
            if conn.execute("SELECT count(*) FROM santa_entry WHERE event_id=?", (event["id"],)).fetchone()[0] >= self.MAX_PARTICIPANTS:
                raise SantaError("Лимит участников достигнут.")
            conn.execute("INSERT INTO santa_entry VALUES (?,?)", (event["id"], user))
            return True

    def leave(self, group, user):
        with self._db() as conn:
            event = self._open(conn, group)
            return bool(conn.execute("DELETE FROM santa_entry WHERE event_id=? AND user_id=?", (event["id"], user)).rowcount)

    def cancel(self, group):
        # Caller must check current rights in the group, not a cached role.
        with self._db() as conn:
            event = self._open(conn, group)
            conn.execute("UPDATE santa_event SET state='cancelled' WHERE id=?", (event["id"],))

    def draw_candidates(self, group, now=None):
        now = int(time.time()) if now is None else now
        with self._db() as conn:
            event = self._open(conn, group)
            if not event["draw_at"] <= now < event["deadline"]:
                raise SantaError("Розыгрыш доступен с даты жеребьёвки до срока подарков.")
            return event["id"], frozenset(row[0] for row in conn.execute(
                "SELECT user_id FROM santa_entry WHERE event_id=?", (event["id"],)))

    def draw(self, group, event_id, snapshot, still_members, now=None):
        now = int(time.time()) if now is None else now
        with self._db() as conn:
            event = self._open(conn, group)
            active = frozenset(row[0] for row in conn.execute(
                "SELECT user_id FROM santa_entry WHERE event_id=?", (event["id"],)))
            if event["id"] != event_id or active != snapshot or not still_members <= snapshot:
                raise SantaError("Список участников изменился. Повторите жеребьёвку.")
            if not event["draw_at"] <= now < event["deadline"]:
                raise SantaError("Розыгрыш недоступен в это время.")
            pairs = pairs_for(still_members)
            conn.executemany("INSERT INTO santa_pair VALUES (?,?,?)",
                             ((event_id, giver, recipient) for giver, recipient in pairs.items()))
            for giver in pairs:
                conn.execute("INSERT INTO santa_notice(event_id,user_id,kind,due) VALUES (?,?,'assignment',?)",
                             (event_id, giver, now))
                if event["deadline"] - now > 3600:
                    due = max(now + 1800, event["deadline"] - 86400)
                    conn.execute("INSERT INTO santa_notice(event_id,user_id,kind,due) VALUES (?,?,'reminder',?)",
                                 (event_id, giver, due))
            conn.execute("UPDATE santa_event SET state='drawn' WHERE id=?", (event_id,))
            return len(pairs)

    def status(self, group, now=None):
        now = int(time.time()) if now is None else now
        with self._db() as conn:
            return conn.execute("""SELECT e.id,e.budget,e.draw_at,e.deadline,e.state,
                CASE WHEN e.state='drawn' THEN (SELECT count(*) FROM santa_pair WHERE event_id=e.id)
                     ELSE (SELECT count(*) FROM santa_entry WHERE event_id=e.id) END AS participants
                FROM santa_event e WHERE group_id=? AND deadline>? AND state IN ('open','drawn')
                ORDER BY id DESC LIMIT 1""", (group, now)).fetchone()

    def assignment(self, event_id, giver):
        with self._db() as conn:
            return conn.execute("""SELECT e.id,e.group_id,e.budget,e.deadline,p.recipient_id
                FROM santa_pair p JOIN santa_event e ON e.id=p.event_id
                WHERE p.event_id=? AND p.giver_id=? AND e.state='drawn'""", (event_id, giver)).fetchone()

    def claim(self, now=None):
        now = int(time.time()) if now is None else now
        with self._db() as conn:
            row = conn.execute("""SELECT n.event_id,n.user_id,n.kind,e.budget,e.deadline,e.group_id
                FROM santa_notice n JOIN santa_event e ON e.id=n.event_id JOIN santa_opt_in o ON o.user_id=n.user_id
                WHERE n.state='queued' AND n.due<=? AND e.deadline>?
                ORDER BY n.due,n.event_id,n.user_id,n.kind LIMIT 1""", (now, now)).fetchone()
            if row:
                conn.execute("""UPDATE santa_notice SET state='claimed'
                    WHERE event_id=? AND user_id=? AND kind=?""", (row["event_id"], row["user_id"], row["kind"]))
            return row

    def finish(self, event, user, kind, state, retry_at=None):
        if state not in ("sent", "unknown", "queued") or (state == "queued") != (retry_at is not None):
            raise ValueError("Invalid notification transition")
        with self._db() as conn:
            conn.execute("""UPDATE santa_notice SET state=?,due=COALESCE(?,due) WHERE event_id=?
                AND user_id=? AND kind=? AND state='claimed'""", (state, retry_at, event, user, kind))
