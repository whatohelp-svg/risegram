"""Build a single transaction for the interrupted, empty 15.0 realm only.

Input must already contain the pinned seed-order fix and the two local gift
migrations. No connection strings, network clients or production defaults.
"""
from pathlib import Path
import hashlib
import sys

def assemble(root):
    paths = sorted((Path(root)/"deploy/migrations").glob("*.up.sql"),
                   key=lambda p:int(p.name.split("_")[0]))
    assert len(paths)==248 and paths[-1].name.startswith("20261121020000_")
    assert hashlib.sha256(paths[0].read_bytes()).hexdigest()=="7a254e05a5e99718c6a28bdf5d2fff77cee48726c21143525f28f0b2aaabde73"
    yield """DO $guard$
    BEGIN
      IF current_database() NOT IN ('flygram_fresh_test','flygram_fresh') THEN RAISE EXCEPTION 'wrong target'; END IF;
      PERFORM pg_advisory_xact_lock(hashtext('flygram-15-fresh'));
      LOCK TABLE public.schema_migrations,flygram_relaunch.realm,public.risegram_bot_receipts,public.risegram_bot_games,public.risegram_web_rounds IN ACCESS EXCLUSIVE MODE NOWAIT;
      IF (SELECT count(*) FROM pg_tables WHERE schemaname='public')<>4 OR
         EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database() AND backend_type='client backend' AND pid<>pg_backend_pid()) OR
         EXISTS (SELECT FROM public.risegram_bot_receipts) OR EXISTS(SELECT FROM public.risegram_bot_games) OR EXISTS(SELECT FROM public.risegram_web_rounds) OR
         (SELECT count(*) FROM flygram_relaunch.realm WHERE singleton AND generation IS NOT NULL)<>1 OR
         (SELECT count(*) FROM public.schema_migrations)<>1 OR
         NOT EXISTS (SELECT FROM public.schema_migrations WHERE version=1 AND dirty)
      THEN RAISE EXCEPTION 'unexpected initial state'; END IF;
    END $guard$;"""
    for p in paths:
        sql=p.read_text()
        if p.name.startswith('0149_'):
            # No writers or existing channels on this database. Keep the index in the same transaction.
            sql=sql.replace('CREATE INDEX CONCURRENTLY IF NOT EXISTS','CREATE INDEX IF NOT EXISTS')
        if p==paths[0]:
            sql=sql.replace("SET statement_timeout = 0;","").replace("SET lock_timeout = 0;","")
        yield sql+"\n;"
    yield """DO $guard$
    BEGIN
      IF EXISTS(SELECT FROM public.users WHERE NOT is_bot AND NOT support AND id<>1250000019)
         OR EXISTS(SELECT FROM public.channels) OR EXISTS(SELECT FROM public.message_boxes)
         OR EXISTS(SELECT FROM public.ton_balances WHERE balance_nanoton<>0)
         OR EXISTS(SELECT FROM public.stars_balances WHERE balance<>0)
         OR NOT EXISTS(SELECT FROM pg_trigger WHERE tgrelid='public.users'::regclass AND NOT tgisinternal AND tgenabled='O')
         OR EXISTS(SELECT 1 FROM pg_index WHERE NOT indisvalid)
         OR NOT EXISTS(SELECT FROM public.users WHERE is_bot OR support)
      THEN RAISE EXCEPTION 'invalid migrated state'; END IF;
      UPDATE public.schema_migrations SET version=20261121020000,dirty=false WHERE version=1 AND dirty;
      IF NOT FOUND THEN RAISE EXCEPTION 'lost version lock'; END IF;
    END $guard$;"""

if __name__=='__main__':
    print('\n'.join(assemble(sys.argv[1])))
