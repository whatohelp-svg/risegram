"""Manual, default-off migration draft. No live/store discovery or startup hook."""
from dataclasses import dataclass
import re
import sqlite3
import hashlib
import json

@dataclass(frozen=True)
class NumberBlock:
    generation: str
    low: str
    high: str

    def __post_init__(self):
        if (not re.fullmatch(r"[0-9a-f]{32}", self.generation) or
                not all(re.fullmatch(r"7986[0-9]{7}", n) for n in (self.low,self.high)) or
                self.low > self.high or int(self.high)-int(self.low) >= 100_000):
            raise ValueError("invalid explicit FlyGram-internal reservation")

# Last-resort DB guards cover all listed incumbent SQL writers, including
# startup backfill, manual corrections, collectible promotion and reconciliation.
SQLITE_TABLES = {
    "users": (("phone", "phone_digits"), None),
    "verified_peer_links": (("phone_digits",), None),
    "admin_account_deletions": (("phone_digits",), None),
    "rg_phone_changes": (("old_phone","new_phone"), None),
    "legacy_numbers": (("phone_digits",), None),
    "user_nft_inventory": (("value",), "item_type"),
    "market_listings": (("value",), "item_type"),
    "reservations": (("value",), "kind"),
}
PG_TABLES = ("users", "collectible_phones")
FENCE = "flygram_reserved_number_v1"


def catalog_digest(rows):
    return hashlib.sha256(json.dumps(sorted(rows),separators=(',',':')).encode()).hexdigest()


def sqlite_guard_rows(conn):
    return conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name LIKE ?",
                        (FENCE+'_%',)).fetchall()


def postgres_guard_rows(conn):
    return conn.execute("""SELECT cls.relname, pg_get_constraintdef(c.oid) FROM pg_constraint c
        JOIN pg_class cls ON cls.oid=c.conrelid JOIN pg_namespace n ON n.oid=cls.relnamespace
        WHERE n.nspname='public' AND cls.relname IN ('users','collectible_phones')
          AND c.conname=%s AND c.contype='c' AND c.convalidated""",(FENCE,)).fetchall()


def _sqlite_digits(value):
    # Pure SQL, works from all SQLite connections (no Python UDF dependency).
    return f"""(WITH RECURSIVE digits(rest,out) AS (
      SELECT COALESCE(CAST({value} AS TEXT),''),''
      UNION ALL SELECT substr(rest,2),out||CASE WHEN substr(rest,1,1) GLOB '[0-9]'
        THEN substr(rest,1,1) ELSE '' END FROM digits WHERE rest<>''
    ) SELECT out FROM digits WHERE rest='')"""


def _sqlite_where(block, columns, condition, prefix):
    tests=[]
    for col in columns:
        digits=_sqlite_digits(prefix+col)
        tests.append(f"({digits} BETWEEN '{block.low}' AND '{block.high}' AND length({digits}) = 11)")
    checked="("+" OR ".join(tests)+")"
    if condition:
        checked=f"lower({prefix}{condition})='number' AND "+checked
    return checked


def install_sqlite(conn,block):
    """Run explicitly against one expected SQLite connection, outside its transaction."""
    if conn.in_transaction:
        raise ValueError("SQLite reservation requires exclusive transaction ownership")
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(f"CREATE TABLE {FENCE}(generation TEXT NOT NULL, low TEXT NOT NULL, high TEXT NOT NULL, digest TEXT NOT NULL)")
        for table,(columns,condition) in SQLITE_TABLES.items():
            if conn.execute(f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {_sqlite_where(block,columns,condition,'')})").fetchone()[0]:
                raise ValueError(f"pre-existing overlap in old SQLite {table}; no fence applied")
            where=_sqlite_where(block,columns,condition,"NEW.")
            changed=", ".join(columns+((condition,) if condition else ()))
            for suffix,op in (("ins","INSERT"),("upd",f"UPDATE OF {changed}")):
                conn.execute(f"CREATE TRIGGER {FENCE}_{table}_{suffix} BEFORE {op} ON {table} "
                  f"WHEN {where} BEGIN SELECT RAISE(ABORT, 'FlyGram reserved number fence'); END")
        conn.execute(f"INSERT INTO {FENCE} VALUES (?,?,?,?)", (block.generation,block.low,block.high,catalog_digest(sqlite_guard_rows(conn))))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def uninstall_sqlite(conn,block,*,never_issued=False):
    # Caller must supply separately verified no fresh issuance; no automatic downgrade.
    if not never_issued or conn.in_transaction:
        raise ValueError("operator proof of no fresh issuance required")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute(f"SELECT generation,low,high FROM {FENCE}").fetchall() != [(block.generation,block.low,block.high)]:
            raise ValueError("SQLite sealed range mismatch")
        for table in SQLITE_TABLES:
            for suffix in ("ins","upd"):
                conn.execute(f"DROP TRIGGER {FENCE}_{table}_{suffix}")
        conn.execute(f"DROP TABLE {FENCE}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def choose_legacy_candidate(conn, candidates):
    """Optional incumbent seam: under its allocation lock, skip sealed/used candidates.
    Guards remain authoritative if an older writer ignores this helper.
    """
    row=conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (FENCE,)).fetchone()
    block=conn.execute(f"SELECT low,high FROM {FENCE}").fetchone() if row else None
    for candidate in candidates:
        if not re.fullmatch(r"7986[0-9]{7}",candidate):
            raise ValueError("candidate not an ordinary app-internal number")
        if block and block[0] <= candidate <= block[1]:
            continue
        if not conn.execute("SELECT 1 FROM users WHERE phone_digits=?", (candidate,)).fetchone():
            return candidate
    raise ValueError("available incumbent allocation not found")


def install_postgres(conn,block,*,bin_index=None):
    from psycopg import sql
    from psycopg.pq import TransactionStatus
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("PostgreSQL reservation requires exclusive transaction ownership")
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '6s'")
        conn.execute("LOCK TABLE public.users, public.collectible_phones IN ACCESS EXCLUSIVE MODE")
        conn.execute(f"CREATE TABLE public.{FENCE}(generation text NOT NULL, low text NOT NULL, high text NOT NULL, digest text NOT NULL)")
        if bin_index is None:
            lo,hi=sql.Literal(block.low),sql.Literal(block.high)
        else:
            if type(bin_index) is not int or not 0<=bin_index<=999 or (
               block.low,block.high)!=("7986"+f"{10000*bin_index:07d}","7986"+f"{10000*bin_index+9999:07d}"):
                raise ValueError("range/bin mismatch")
            lo=sql.SQL("('7986'||lpad(({}*10000)::text,7,'0'))").format(sql.Literal(bin_index))
            hi=sql.SQL("('7986'||lpad(({}*10000+9999)::text,7,'0'))").format(sql.Literal(bin_index))
        for p in PG_TABLES:
            table=sql.Identifier("public",p)
            constraint=sql.Identifier(FENCE)
            normalized=sql.SQL("regexp_replace(coalesce(phone,''), '[^0-9]', '', 'g')")
            clause=sql.SQL("(length({n})=11 AND {n} BETWEEN {a} AND {b})").format(
                n=normalized,a=lo,b=hi)
            if conn.execute(sql.SQL("SELECT EXISTS(SELECT 1 FROM {} WHERE {})").format(table,clause)).fetchone()[0]:
                raise ValueError(f"pre-existing overlap in old native {p}; no fence applied")
            conn.execute(sql.SQL("ALTER TABLE {} ADD CONSTRAINT {} CHECK (NOT {})").format(table,constraint,clause))
        conn.execute(sql.SQL(f"INSERT INTO public.{FENCE} VALUES (%s,{{}},{{}},%s)").format(lo,hi),
                     (block.generation,catalog_digest(postgres_guard_rows(conn))))


def uninstall_postgres(conn,block,*,never_issued=False):
    from psycopg import sql
    from psycopg.pq import TransactionStatus
    if not never_issued or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("operator proof of no fresh issuance and idle transaction required")
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '3s'")
        conn.execute("LOCK TABLE public.users, public.collectible_phones IN ACCESS EXCLUSIVE MODE")
        if conn.execute(f"SELECT generation,low,high FROM public.{FENCE}").fetchall() != [(block.generation,block.low,block.high)]:
            raise ValueError("native sealed range mismatch")
        for p in PG_TABLES:
            conn.execute(sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(sql.Identifier("public",p),sql.Identifier(FENCE)))
        conn.execute(f"DROP TABLE public.{FENCE}")
