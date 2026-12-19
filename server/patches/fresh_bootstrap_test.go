package postgres

import (
 "context"
 "os"
 "strings"
 "testing"
 "github.com/jackc/pgx/v5"
)
func TestFlyGramFreshRolesAndMigration(t *testing.T) {
 dsn := os.Getenv("TELESRV_TEST_POSTGRES_DSN")
 if dsn == "" {t.Fatal("synthetic fresh fixture DSN is required")}
 parsed, err := pgx.ParseConfig(dsn)
 if err != nil || parsed.Host != "127.0.0.1" || parsed.Database != "flygram_fresh_test" || parsed.User != "flygram_fixture_owner" {
  t.Fatal("test is restricted to the disposable loopback fixture")
 }
 ctx:=context.Background()
 conn,err:=pgx.ConnectConfig(ctx,parsed)
 if err!=nil {t.Fatal(err)}
 defer conn.Close(ctx)
 var empty, limited bool
 if err:=conn.QueryRow(ctx,`SELECT to_regclass('public.schema_migrations') IS NULL AND to_regclass('public.users') IS NULL,
 NOT has_parameter_privilege(current_user,'session_replication_role','SET')`).Scan(&empty,&limited);err!=nil||!empty||!limited{
  t.Fatalf("expected empty, limited fixture; empty=%v limited=%v err=%v",empty,limited,err)
 }
 for i:=0; i<2; i++ {
  status,err:=MigrateAndStatus(dsn)
  if err!=nil || status.Dirty || status.Empty || status.Version!=20261121020000{
   t.Fatalf("pass %d: status=%+v err=%v",i,status,err)
  }
 }
 var triggers, people, channelCount int
 if err:=conn.QueryRow(ctx,`SELECT (SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgrelid='public.users'::regclass AND tgenabled='O'),
 (SELECT count(*) FROM users WHERE NOT is_bot AND NOT support),
 (SELECT count(*) FROM channels)`).Scan(&triggers,&people,&channelCount);err!=nil||triggers==0||people!=0||channelCount!=0 {
  t.Fatalf("unexpected post-migration baseline: user triggers=%d, people=%d, channels=%d, err=%v",triggers,people,channelCount,err)
 }
 var builtins string
 if err:=conn.QueryRow(ctx,`SELECT string_agg(username, ',' ORDER BY username) FROM users WHERE is_bot OR support`).Scan(&builtins);err!=nil||strings.TrimSpace(builtins)==""{
  t.Fatalf("missing canonical built-ins: %v",err)
 }
}
