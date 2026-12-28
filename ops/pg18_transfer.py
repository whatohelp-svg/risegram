"""Offline migration of FlyGram PG18. Credentials only via injected environment."""

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

if __package__:
    from .flygram_destination import destination
else:
    from flygram_destination import destination
MEDIA = {"star_gift_collectible_models", "star_gift_collectible_patterns",
         "star_gift_catalog_revisions"}
CRITICAL = {"users", "auth_keys", "authorizations", "private_messages", "channel_messages",
            "message_boxes", "peer_star_gifts", "unique_star_gifts", "stars_balances",
            "stars_transactions", "bot_stars_payments", "ton_balances", "premium_payment_intents"}
PGP = 'compress-algo=2,compress-level=6,cipher-algo=aes256'
MAX_BLOCK = 2_000_000


class Stop(RuntimeError):
    pass


def require(ok, message):
    if not ok:
        raise Stop(message)


class Ingress:
    """Additional headroom check for a dedicated Linux job, including schema and TLS."""
    def __init__(self, limit):
        self.paths = [p for p in Path('/sys/class/net').glob('*/statistics/rx_bytes')
                      if p.parents[1].name != 'lo']
        require(self.paths and 0 < limit <= 75_000_000, 'Missing network meter or bad ceiling')
        self.limit = limit
        self.start = self.read()

    def read(self):
        return sum(int(p.read_text()) for p in self.paths)

    def check(self, reserve=0):
        used = self.read() - self.start
        require(0 <= used <= self.limit-reserve, 'Ingress safety stop')
        return used


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def scalar(db, sql, args=None):
    return db.execute(sql, args).fetchone()[0]


def configure(db):
    for setting in ("time zone 'UTC'", "datestyle='ISO, YMD'", "bytea_output='hex'",
                    "extra_float_digits=3", "intervalstyle='postgres'", "lc_monetary='C'",
                    "search_path=pg_catalog,public", "lock_timeout='5s'", "statement_timeout='180s'"):
        db.execute("SET LOCAL " + setting)


def params(dsn, target):
    if target:
        try:
            cfg = destination(dsn)
        except RuntimeError:
            raise Stop("Wrong destination or missing CA") from None
    else:
        cfg = conninfo_to_dict(dsn)
        host = cfg.get('host', '')
        require(not (set(cfg) - {'user','password','host','port','dbname','sslmode',
                             'channel_binding','sslrootcert','application_name'})
                and not any(os.getenv(k) for k in ('PGSERVICE','PGHOSTADDR','PGOPTIONS')),
                'Unexpected DSN option')
        require(re.fullmatch(r'ep-[a-z0-9-]+\.[a-z0-9.-]+\.neon\.tech',host)
                and '-pooler.' not in host and cfg.get('dbname') == 'flygram_fresh',
                'Expected direct Neon source')
        cfg['sslrootcert'] = 'system'
    cfg.update(sslmode='verify-full', connect_timeout='12', application_name='flygram_pg18_transfer')
    return cfg


def inventory(db):
    return db.execute("""
      SELECT n.nspname,c.relname,array_agg(a.attname ORDER BY a.attnum),
        array_agg(a.attname ORDER BY a.attnum) FILTER(WHERE a.attgenerated=''),
        bool_or(a.attname='animation_json' AND a.atttypid='jsonb'::regtype)
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
      WHERE n.nspname IN ('public','flygram_relaunch') AND c.relkind='r'
      GROUP BY 1,2 ORDER BY 1,2""").fetchall()


def sequences(db):
    names = db.execute("""SELECT schemaname,sequencename FROM pg_sequences
        WHERE schemaname IN ('public','flygram_relaunch') ORDER BY 1,2""")
    return {s:(db.execute('SELECT last_value,is_called FROM '+s).fetchone())
            for ns,name in names for s in [quote(ns)+'.'+quote(name)]}


def fingerprint(db, table):
    return db.execute(f"""SELECT count(*),sha256(coalesce(string_agg(h,''::bytea ORDER BY h),''::bytea))
        FROM (SELECT sha256(convert_to(t::text,'UTF8')) h FROM {table} t) q""").fetchone()


def structure(db):
    # Hash definitions on each server. Exclude grants, owners and extension implementation.
    return db.execute(r"""
    WITH objs AS (
      SELECT c.oid,c.relkind,c.relname,n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname IN ('public','flygram_relaunch')
    ), raw_defs AS (
      SELECT 'index' k,schemaname||'.'||indexname nm,indexdef val FROM pg_indexes
       WHERE schemaname IN ('public','flygram_relaunch')
      UNION ALL SELECT 'constraint',o.nspname||'.'||o.relname||'.'||c.conname,pg_get_constraintdef(c.oid,true)
        FROM pg_constraint c JOIN objs o ON c.conrelid=o.oid
      UNION ALL SELECT 'view',nspname||'.'||relname,pg_get_viewdef(oid) FROM objs WHERE relkind='v'
      UNION ALL SELECT 'trigger',o.nspname||'.'||o.relname||'.'||t.tgname,pg_get_triggerdef(t.oid)
        FROM pg_trigger t JOIN objs o ON o.oid=t.tgrelid WHERE NOT t.tgisinternal
      UNION ALL SELECT 'column',o.nspname||'.'||o.relname||'.'||a.attname,
         jsonb_build_array(format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,
           a.attgenerated,pg_get_expr(d.adbin,d.adrelid))::text
         FROM objs o JOIN pg_attribute a ON a.attrelid=o.oid
         LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
         WHERE o.relkind='r' AND a.attnum>0 AND NOT a.attisdropped
      UNION ALL SELECT 'seq',schemaname||'.'||sequencename,
         jsonb_build_array(start_value,min_value,max_value,increment_by,cycle,cache_size)::text
         FROM pg_sequences WHERE schemaname IN ('public','flygram_relaunch')
      UNION ALL SELECT 'function',n.nspname||'.'||p.proname,pg_get_functiondef(p.oid)
         FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname IN ('public','flygram_relaunch') AND p.prokind IN ('f','p')
         AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=p.oid AND d.deptype='e')
    )
    , defs AS (
      SELECT k,nm,case when k in ('constraint','index') then
        regexp_replace(regexp_replace(regexp_replace(val,
        '\(ARRAY\[((?:''[a-zA-Z0-9_ .-]+''::character varying,? ?)+)\]\)::text\[\]', 'ARRAY[\1]','g'),
        'ARRAY\[((?:''[a-zA-Z0-9_ .-]+''::character varying,? ?)+)\]::text\[\]', 'ARRAY[\1]','g'),
        '\(?(''[a-zA-Z0-9_ .-]+''::character varying)\)?::text','\1','g')
        else val end val FROM raw_defs
    )
    SELECT k,count(*),sha256(convert_to(string_agg(jsonb_build_array(nm,val)::text,'' ORDER BY nm COLLATE "C",val COLLATE "C"),'UTF8'))
    FROM defs GROUP BY k ORDER BY k COLLATE "C" """).fetchall()


def dump_schema(src, cfg):
    snap = scalar(src, "SELECT pg_export_snapshot()")
    env = {k:v for k,v in os.environ.items() if k in ('PATH','LD_LIBRARY_PATH','LANG','HOME')}
    env.update({'PG'+('DATABASE' if k=='dbname' else k.upper()):str(v) for k,v in cfg.items()
                if k in ('host','port','user','password','dbname','sslmode','sslrootcert')})
    env.update(PGCONNECT_TIMEOUT='12',PGOPTIONS='-c default_transaction_read_only=on')
    archive = subprocess.run(['pg_dump','-w','-Fc','-s','-n','public','-n','flygram_relaunch',
                        '--snapshot='+snap,'--lock-wait-timeout=5s'],
                        env=env,check=True,capture_output=True,timeout=180).stdout
    def section(part):
        script = subprocess.run(['pg_restore','--no-owner','--no-privileges','--no-tablespaces',
                     '--section='+part,'-f','-'],input=archive,env=env,check=True,
                     capture_output=True,timeout=50).stdout.decode()
        script = re.sub(r'^\\(?:un)?restrict [a-zA-Z0-9]+$', '',script,flags=re.M)
        # Managed targets already own public.
        script = re.sub(r"^(?:CREATE SCHEMA public;|COMMENT ON SCHEMA public IS 'standard public schema';)$",
                        '',script,flags=re.M)
        require(not re.search(r'^\\',script,re.M),'Unexpected psql command')
        return script
    return section('pre-data'),section('post-data')


def streams(info, media):
    ns, name, cols, writable, has_json = info
    table = quote(ns)+'.'+quote(name)
    stored = ','.join(map(quote,writable))
    projection = ','.join('v.'+quote(c) for c in writable)
    rows = f'SELECT t::text AS line FROM {table} t'
    join = ''
    if name in media and has_json:
        # Deduplicate exact jsonb::text bytes, never rely on the original asset's hash alone.
        sha = "encode(sha256(convert_to(t.animation_json::text,'UTF8')),'hex')"
        assets = f"""SELECT DISTINCT ON ({sha}) ROW({sha},t.animation_json)::text AS line
                    FROM {table} t WHERE t.animation_json IS NOT NULL ORDER BY {sha}"""
        yield assets, "INSERT INTO pg_temp.fg_asset SELECT (x::pg_temp.fg_asset).* FROM raw"
        masked = ','.join(f'to_jsonb({sha})' if c=='animation_json' else 't.'+quote(c) for c in cols)
        rows = f'SELECT ROW({masked})::{table}::text AS line FROM {table} t'
        projection = ','.join('a.payload' if c=='animation_json' else 'v.'+quote(c) for c in writable)
        join = " LEFT JOIN pg_temp.fg_asset a ON a.hash=(v.animation_json#>>'{}')"
    yield rows, f"""INSERT INTO {table} ({stored}) OVERRIDING SYSTEM VALUE
          SELECT {projection} FROM (SELECT (x::{table}).* FROM raw) v {join}"""


def compressed(rows):
    return f"""WITH data AS ({rows}), sizes AS (
       SELECT line, sum(octet_length(line)+4) OVER (ROWS UNBOUNDED PRECEDING) / 1800000 AS batch FROM data
    ) SELECT public.pgp_sym_encrypt_bytea(convert_to(array_agg(line)::text,'UTF8'),%s,'{PGP}') AS packet
      FROM sizes GROUP BY batch"""


def transfer_stream(src,dst,query,insert,key,budget,meter):
    # Recheck on the server even if the second pass uses different row grouping.
    guarded = f"""WITH packets AS MATERIALIZED ({query}),
        limits AS (SELECT sum(octet_length(packet)) <= %s AND max(octet_length(packet)) <= %s AS ok FROM packets)
        SELECT CASE WHEN limits.ok THEN packet END FROM packets CROSS JOIN limits"""
    with src.cursor(name='fg_packets', binary=True) as cur:
        cur.execute(guarded,(key,budget[0],MAX_BLOCK))
        while True:
            if meter:
                meter.check(MAX_BLOCK + 1_000_000)
            row = cur.fetchone()
            if row is None:
                break
            block = row[0]
            require(isinstance(block,bytes), 'Binary cap or format failure')
            budget[0] -= len(block)
            require(len(block)<=MAX_BLOCK and budget[0]>=0, 'Wire payload cap breached')
            dst.execute("""WITH raw AS (
                SELECT unnest(convert_from(public.pgp_sym_decrypt_bytea(%s::bytea,%s),'UTF8')::text[]) x
                ) """+insert,(block,key))


def probe(src,dst,key):
    # Incompressible small block exercises both drivers and the target extension.
    n, blob, checksum = src.execute(f"""
      WITH packet AS MATERIALIZED (SELECT public.pgp_sym_encrypt_bytea(public.gen_random_bytes(1024),%s,'{PGP}') b)
      SELECT octet_length(b),b,sha256(public.pgp_sym_decrypt_bytea(b,%s)) FROM packet""",
      (key,key),binary=True).fetchone()
    require(len(blob)==n and isinstance(blob,bytes) and 1024 <= n <= 1280,'Binary probe failed')
    require(scalar(dst,'SELECT sha256(public.pgp_sym_decrypt_bytea(%s::bytea,%s))',(blob,key))==checksum,
            'Target decryption mismatch')
    print('Binary probe payload:',n,'bytes',flush=True)
    return n


def inactive(db, verifier_pid=0):
    db.execute("SELECT pg_stat_clear_snapshot()")
    return scalar(db,"""SELECT NOT EXISTS(SELECT FROM pg_stat_activity
          WHERE datname=current_database() AND pid<>pg_backend_pid() AND pid<>%s AND backend_type='client backend')""", (verifier_pid,))


def migrate(src,dst,cfg,cap,local=False,rollback=False,meter=None):
    key = secrets.token_hex(32)
    src.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    for db in (src,dst):
        configure(db)
        require(db.info.server_version//10000==18,'PostgreSQL 18 required')
    # defaultdb is supplied by the provider. Reject existing application objects
    # even outside the two schemas copied by this utility.
    require(scalar(dst, """SELECT NOT EXISTS (
        SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
        AND c.relkind IN ('r','p','f','v','m','S')
        AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass
          AND d.objid=c.oid AND d.deptype='e'))
        AND NOT EXISTS (SELECT FROM pg_namespace WHERE nspname='flygram_relaunch')
        AND NOT EXISTS (SELECT FROM pg_largeobject_metadata)
        AND NOT EXISTS (SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
           WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
           AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_proc'::regclass
           AND d.objid=p.oid AND d.deptype='e'))"""),'Target must be empty')
    require(scalar(dst,"SELECT pg_try_advisory_xact_lock(7314914840179)"),'Transfer already running')
    require(inactive(src) and inactive(dst), 'Other clients present; keep all writers stopped')
    tables = inventory(src)
    start = sequences(src)
    schema = structure(src)
    if not local:
        require(len(tables)==278 and len(start)==78 and CRITICAL <= {r[1] for r in tables},
                'Source inventory changed')
        require(scalar(src, """SELECT EXISTS(SELECT FROM flygram_relaunch.realm WHERE singleton
                    AND encode(sha256(convert_to(generation,'UTF8')),'hex')=%s)""",
                    (os.environ['FLYGRAM_AIVEN_REALM_SHA256'],)), 'Source realm mismatch')
        require(scalar(dst,"""SELECT current_database()='defaultdb'
            AND current_setting('max_connections')::int=20
            AND current_setting('superuser_reserved_connections')::int=3
            AND current_setting('reserved_connections')::int=0"""), 'Unexpected slot budget')
        require(scalar(src,"SELECT count(*) FROM pg_largeobject_metadata")==0,'Large objects require separate handling')
        require(scalar(src,"SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE relkind IN ('r','p','m','f','S','v') AND nspname NOT LIKE 'pg_%' AND nspname NOT IN ('public','flygram_relaunch','information_schema')")==0,'Unexpected application schema')
    for ext in ('pgcrypto','pg_trgm','pg_stat_statements'):
        dst.execute('CREATE EXTENSION IF NOT EXISTS '+ext+' WITH SCHEMA public')
    prior = meter.check() if meter else 0
    budget = [cap-probe(src,dst,key)]
    if meter:
        print("Binary probe network delta", meter.check()-prior, flush=True)
    media = MEDIA | ({'test_models'} if local else set())
    # Fail before data transfer if the whole snapshot would not fit.
    total = 0
    for info in tables:
        for q,_ in streams(info,media):
            n,largest = src.execute("""SELECT coalesce(sum(octet_length(packet)),0),coalesce(max(octet_length(packet)),0)
                      FROM ("""+compressed(q)+") p",(key,)).fetchone()
            total += int(n)
            require(largest<=MAX_BLOCK and total<=budget[0], 'Snapshot over budget')
    print('Planned binary data bytes:',total,flush=True)
    if meter:
        meter.check(total + 10_000_000)
    before,after = dump_schema(src,cfg)
    if meter:
        meter.check(total + 5_000_000)
    dst.execute(before,prepare=False)
    configure(dst)
    dst.execute("CREATE TEMP TABLE fg_asset(hash text primary key,payload jsonb NOT NULL) ON COMMIT DROP")
    checks = {}
    for info in tables:
        name = info[1]
        table = quote(info[0])+'.'+quote(name)
        if name in media:
            dst.execute('TRUNCATE pg_temp.fg_asset')
        for q,insert in streams(info,media):
            transfer_stream(src,dst,compressed(q),insert,key,budget,meter)
        checks[table]=fingerprint(src,table)
        require(checks[table]==fingerprint(dst,table),'Row verification failed for '+table)
        if name in CRITICAL:
            print('Verified',name,checks[table][0],flush=True)
    dst.execute(after,prepare=False)
    configure(dst)
    for name, (value,called) in start.items():
        dst.execute("SELECT setval(%s::regclass,%s,%s)",(name,value,called))
    require(sequences(src)==start==sequences(dst),'Sequence mismatch')
    require(inventory(dst)==tables and structure(dst)==schema,'Structure mismatch')
    require(inactive(src) and inactive(dst),'Concurrent client connected')
    require(all(fingerprint(dst,t)==v for t,v in checks.items()),'Final row mismatch')
    require(scalar(dst,'SELECT pg_database_size(current_database())')<800_000_000,'Insufficient disk reserve')
    verifier_pid = 0
    if not local:
        # Recheck in a new transaction. A repeatable read alone cannot detect short-lived writers.
        with psycopg.connect(**cfg) as final:
            final.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            configure(final)
            # PostgreSQL can briefly retain the closing read-only backend in pg_stat_activity.
            # Whitelist only our verifier. All unrelated clients still abort the copy.
            verifier_pid = scalar(final, "SELECT pg_backend_pid()")
            require(inventory(final)==tables and structure(final)==schema and sequences(final)==start,
                    'Source metadata changed during transfer')
            require(all(fingerprint(final,t)==v for t,v in checks.items()), 'Source data changed')
    require(inactive(src, verifier_pid) and inactive(dst),'Client reconnected during final verification')
    if meter:
        print('Measured total ingress',meter.check(1_000_000),flush=True)
    if rollback:
        dst.rollback()
    else:
        dst.commit()
    print('Rolled back test' if rollback else 'Target committed',len(tables),'tables',len(start),
          'sequences',sum(c[0] for c in checks.values()),'rows',cap-budget[0],'payload bytes',flush=True)
    return checks


def verify_committed(target, tables, schema, seqs, checks):
    # Do not retry the copy if verification fails after a successful commit.
    with psycopg.connect(**target) as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        configure(db)
        require(inactive(db), 'Unexpected destination clients after commit')
        require(inventory(db)==tables and structure(db)==schema and sequences(db)==seqs,
                'Destination metadata mismatch after commit')
        require(all(fingerprint(db,t)==v for t,v in checks.items()),
                'Destination data mismatch after commit')
    print("Reconnected and verified committed destination",len(checks),"tables",flush=True)


def main():
    require(os.getenv('FG_WRITERS_STOPPED')=='confirmed' and os.getenv('FG_TARGET_EMPTY')=='confirmed',
            'Offline cutover only')
    cap = int(os.environ['FG_PAYLOAD_LIMIT'])
    require(0<cap<=60_000_000,'Invalid cap')
    meter = Ingress(int(os.environ['FG_INGRESS_LIMIT']))
    cfg = params(os.environ['FG_SOURCE_DSN'],False)
    target = params(os.environ['FLYGRAM_AIVEN_URL'],True)
    with psycopg.connect(**cfg) as src, psycopg.connect(**target) as dst:
        checks = migrate(src,dst,cfg,cap,meter=meter)
        tables, schema, seqs = inventory(src), structure(src), sequences(src)
    verify_committed(target,tables,schema,seqs,checks)
    print('Final measured network ingress',meter.check(),flush=True)


if __name__=='__main__':
    try:
        main()
    except Stop as e:
        print('Stopped:',str(e),file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        # Do not print exception details, offending rows, DSNs or child command lines.
        print('Stopped:',type(e).__name__,getattr(e,'sqlstate',None),file=sys.stderr)
        sys.exit(1)
