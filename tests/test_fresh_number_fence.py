import ast
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from fresh_number_fence import (
    NumberBlock, FENCE, SQLITE_TABLES, install_sqlite, uninstall_sqlite,
    choose_legacy_candidate, install_postgres, uninstall_postgres,
)

# Synthetic row values used only in disposable test databases.
BLOCK=NumberBlock("f"*32,"79869999000","79869999009")
IN=BLOCK.low
FMT="+7 (986) 999-90-02"
OUT="79869999010"
ROWS={
    "users": ("INSERT INTO users(phone,phone_digits) VALUES(?,?)",(FMT,None)),
    "legacy_numbers": ("INSERT INTO legacy_numbers(phone_digits) VALUES(?)",(IN,)),
    "user_nft_inventory": ("INSERT INTO user_nft_inventory(tg_id,item_type,value) VALUES(1,'number',?)",(IN,)),
    "market_listings": ("INSERT INTO market_listings(seller_id,item_id,item_type,value,price) VALUES(1,1,'number',?,0)",(IN,)),
    "reservations": ("INSERT INTO reservations(kind,value,tg_id,expires_at) VALUES('number',?,1,'2099')",(IN,)),
    "rg_phone_changes": ("INSERT INTO rg_phone_changes VALUES(1,1,1,?,?,0)",(OUT,IN)),
    "verified_peer_links": ("INSERT INTO verified_peer_links VALUES(1,1,?)",(IN,)),
    "admin_account_deletions": ("INSERT INTO admin_account_deletions(phone_digits,status,requested_at,execute_at,completed_at,actor_telegram_id,command_key) VALUES(?,'active','0','0',NULL,1,'qa')",(IN,)),
}

def sqlite_schema(conn):
    tree=ast.parse(Path("database.py").read_text())
    definition=next(s.value for s in tree.body if isinstance(s,ast.Assign)
                    and isinstance(s.targets[0],ast.Name) and s.targets[0].id=="SCHEMA")
    for entry in ast.literal_eval(definition):
        conn.execute(entry)
    conn.commit()

class SQLiteTests(unittest.TestCase):
    def test_every_authoritative_sqlite_table_checks_preexisting_overlap(self):
        self.assertEqual(set(ROWS),set(SQLITE_TABLES))
        for table, (sql_,args) in ROWS.items():
            with self.subTest(table=table), sqlite3.connect(":memory:") as c:
                sqlite_schema(c)
                c.execute(sql_,args).close()
                c.commit()
                with self.assertRaisesRegex(ValueError,table):install_sqlite(c,BLOCK)
                self.assertEqual(c.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE ?",(FENCE+"%",)).fetchone(),(0,))
                self.assertEqual(c.execute(f"SELECT count(*) FROM {table}").fetchone(),(1,))

    def test_all_fences_other_process_administration_and_login_continue(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"old-fixture.sqlite3"
            with sqlite3.connect(path) as c:
                sqlite_schema(c)
                c.execute("INSERT INTO users(phone,phone_digits) VALUES(?,?)",(OUT,OUT))
                c.commit()
                install_sqlite(c,BLOCK)
            with sqlite3.connect(path) as other:
                for table,(sql_,args) in ROWS.items():
                    with self.subTest(table=table), self.assertRaises(sqlite3.IntegrityError):other.execute(sql_,args)
                    other.rollback()
                self.assertEqual(other.execute("SELECT phone_digits FROM users WHERE phone_digits=?",(OUT,)).fetchone(),(OUT,))
                other.execute("UPDATE users SET last_seen='fixture' WHERE phone_digits=?",(OUT,))
                for sql_,args in [
                    ("UPDATE users SET phone_digits=? WHERE phone_digits=?",(IN,OUT)),
                    ("UPDATE users SET phone=? WHERE phone_digits=?",(FMT,OUT)),
                    ("INSERT INTO reservations(kind,value,tg_id,expires_at) VALUES('username',?,1,'2099')",(IN,)),
                ][:2]:
                    with self.assertRaises(sqlite3.IntegrityError):other.execute(sql_,args)
                other.execute("INSERT INTO reservations(kind,value,tg_id,expires_at) VALUES('username',?,1,'2099')",(IN,))
                with self.assertRaises(sqlite3.IntegrityError):other.execute("UPDATE reservations SET kind='number'")
                self.assertNotIn("*",choose_legacy_candidate(other,[IN,OUT,"79869999011"]))
                self.assertEqual(choose_legacy_candidate(other,[IN,OUT,"79869999011"]),"79869999011")
                other.commit()
                with self.assertRaises(ValueError):uninstall_sqlite(other,BLOCK)
                uninstall_sqlite(other,BLOCK,never_issued=True)
                other.execute("INSERT INTO users(phone,phone_digits) VALUES(?,?)",(IN,IN))
                self.assertEqual(other.execute("SELECT last_seen FROM users WHERE phone_digits=?",(OUT,)).fetchone(),("fixture",))

    def test_sqlite_writer_cannot_pass_while_reservation_lock_held(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"old-fixture.sqlite3"
            with sqlite3.connect(path,timeout=0) as older,sqlite3.connect(path,timeout=0) as migrator:
                sqlite_schema(older)
                older.execute("BEGIN IMMEDIATE")
                older.execute("INSERT INTO users(phone_digits) VALUES(?)",(IN,))
                with self.assertRaises(sqlite3.OperationalError):install_sqlite(migrator,BLOCK)
                older.commit()
                with self.assertRaises(ValueError):install_sqlite(migrator,BLOCK)

@unittest.skipUnless(os.getenv("FLYGRAM_QA_PG_DSN"),"Set exact disposable PostgreSQL fixture DSN")
class PostgresTests(unittest.TestCase):
    def test_pinned_native_fence_rolls_back_on_overlap_then_fences_native_writers(self):
        import psycopg
        from psycopg.errors import CheckViolation
        dsn=os.environ["FLYGRAM_QA_PG_DSN"]
        self.assertEqual(dsn,"postgresql://fixture:fixture-only@127.0.0.1:5432/flygram_fence_qa?sslmode=disable")
        with psycopg.connect(dsn,autocommit=True) as c, psycopg.connect(dsn,autocommit=True) as writer:
            sql_="""INSERT INTO public.users(access_hash,phone,first_name,last_name,username,country_code)
                 VALUES(123,%s,'Synthetic','Fixture','','RU') RETURNING id"""
            identity=c.execute(sql_,(IN,)).fetchone()[0]
            with self.assertRaisesRegex(ValueError,"users"):install_postgres(c,BLOCK)
            self.assertIsNone(c.execute("SELECT to_regclass('public.flygram_reserved_number_v1')").fetchone()[0])
            safe_out="79869989010"
            c.execute("UPDATE public.users SET phone=%s WHERE id=%s",(safe_out,identity))
            # The exact production-shaped plan uses index-only expressions.
            from incumbent_number_seal import INDEX
            live_plan=NumberBlock("a"*32,"79869990000","79869999999")
            install_postgres(c,live_plan,bin_index=INDEX)
            self.assertEqual(writer.execute("SELECT id FROM public.users WHERE phone=%s",(safe_out,)).fetchone(),(identity,))
            writer.execute("UPDATE public.users SET last_seen_at=1 WHERE id=%s",(identity,))
            self.assertRaises(CheckViolation,writer.execute,sql_,(live_plan.low,))
            self.assertRaises(CheckViolation,writer.execute,
                "UPDATE public.users SET phone=%s WHERE id=%s",(live_plan.low,identity))
            self.assertRaises(CheckViolation,writer.execute,
                "UPDATE public.users SET phone=%s WHERE id=%s",("+"+live_plan.low,identity))
            with self.assertRaises(ValueError): uninstall_postgres(c,live_plan)
            uninstall_postgres(c,live_plan,never_issued=True)
            c.execute("UPDATE public.users SET phone=%s WHERE id=%s",(IN,identity))
            self.assertEqual(c.execute("SELECT last_seen_at FROM public.users WHERE id=%s",(identity,)).fetchone(),(1,))
