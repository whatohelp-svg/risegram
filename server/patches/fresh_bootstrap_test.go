package postgres

import (
 "context"
 "crypto/rand"
 "os"
 "strings"
 "testing"
 "github.com/jackc/pgx/v5"
 appauth "telesrv/internal/app/auth"
 "telesrv/internal/domain"
 "telesrv/internal/store"
 "telesrv/internal/store/memory"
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
 (SELECT count(*) FROM users WHERE NOT is_bot AND NOT support AND id <> $1),
 (SELECT count(*) FROM channels)`,domain.GiftRelayerUserID).Scan(&triggers,&people,&channelCount);err!=nil||triggers==0||people!=0||channelCount!=0 {
  t.Fatalf("unexpected post-migration baseline: user triggers=%d, people=%d, channels=%d, err=%v",triggers,people,channelCount,err)
 }
 var builtins string
 if err:=conn.QueryRow(ctx,`SELECT string_agg(username, ',' ORDER BY username) FROM users WHERE is_bot OR support`).Scan(&builtins);err!=nil||strings.TrimSpace(builtins)==""{
  t.Fatalf("missing canonical built-ins: %v",err)
 }
}

func TestFlyGramFreshNativeSignupAndChannel(t *testing.T) {
 dsn:=os.Getenv("TELESRV_TEST_POSTGRES_DSN")
 parsed,err:=pgx.ParseConfig(dsn)
 if err!=nil || parsed.Host!="127.0.0.1" || parsed.Database!="flygram_fresh_test" || parsed.User!="flygram_fixture_owner"{
  t.Fatal("test is restricted to the disposable loopback fixture")
 }
 pool:=testPool(t)
 ctx:=context.Background()
 authors:=NewAuthorizationStore(pool)
 users:=NewUserStore(pool)
 messages:=NewMessageStore(pool)
 svc:=appauth.NewService(users,authors,memory.NewCodeStore(),nil,nil,"12345",
  appauth.WithLoginMessages(messages,NewDialogStore(pool)), appauth.WithLoginCodeDelivery(messages))
 var key store.AuthKeyData
 if _,err:=rand.Read(key.ID[:]);err!=nil {t.Fatal(err)}
 if _,err:=rand.Read(key.Value[:]);err!=nil {t.Fatal(err)}
 if err:=NewAuthKeyStore(pool).Save(ctx,key);err!=nil{t.Fatal(err)}
 phone:="+12025550113"
 code,err:=svc.SendCode(ctx,phone)
 if err!=nil{t.Fatal(err)}
 auth:=domain.Authorization{AuthKeyID:key.ID}
 if _,_,signup,err:=svc.SignIn(ctx,auth,phone,code,"12345");err!=nil||!signup{t.Fatalf("fresh native signup required=%v err=%v",signup,err)}
 user,_,err:=svc.SignUp(ctx,auth,phone,code,"FlyGram","Fixture")
 if err!=nil||user.ID<=0{t.Fatalf("signup created no account: %v",err)}
 persisted,found,err:=authors.ByAuthKey(ctx,key.ID)
 if err!=nil||!found||persisted.UserID!=user.ID{t.Fatalf("new auth binding missing: %v",err)}
 channels:=NewChannelStore(pool)
 result,err:=channels.CreateChannel(ctx,domain.CreateChannelRequest{CreatorUserID:user.ID,Title:"Fresh fixture",Broadcast:true,Date:1797609600})
 if err!=nil||result.Channel.ID<=0{t.Fatalf("new channel missing: %v",err)}
 const alias="flygram"
 updated,err:=channels.UpdateUsername(ctx,domain.UpdateChannelUsernameRequest{UserID:user.ID,ChannelID:result.Channel.ID,Username:alias})
 if err!=nil||updated.ID!=result.Channel.ID{t.Fatalf("public alias update failed: %v",err)}
 channel,found,err:=channels.ResolvePublicChannelUsername(ctx,0,alias)
 if err!=nil||!found||channel.ID!=result.Channel.ID||!channel.Broadcast{t.Fatalf("public broadcast lookup failed: %v",err)}

 if domain.OfficialSystemUser().Username!="" { t.Fatal("service username visible") }
 for _,digits:=range []string{"123","888","8881","888123456789012"} {
    if domain.NormalizePhone(digits)!=digits {t.Fatalf("rejected %s",digits)}
 }
 for _,digits:=range []string{"12","8881234567890123"} {
    if domain.NormalizePhone(digits)!="" {t.Fatalf("accepted %s",digits)}
 }
 group,err:=channels.CreateChannel(ctx,domain.CreateChannelRequest{CreatorUserID:user.ID,Title:"chat",Megagroup:true,Date:1797609601})
 if err!=nil||group.Channel.ID!=2||result.Channel.ID!=1{t.Fatalf("fixture channel IDs: %d %d err=%v",result.Channel.ID,group.Channel.ID,err)}
 if _,err=pool.Exec(ctx,"UPDATE users SET username='risegram' WHERE id=777000");err!=nil{t.Fatal(err)}
 script,err:=os.ReadFile("/tmp/community15.sql")
 if err!=nil {t.Fatal(err)}
 if _,err=pool.Exec(ctx,string(script));err!=nil{t.Fatal(err)}
 for handle,id:=range map[string]int64{"flygram":1,"devblog":1,"group":2,"chat":2}{
    peer,ok,e:=channels.ResolvePublicChannelUsername(ctx,user.ID,handle)
    if e!=nil||!ok||peer.ID!=id{t.Fatalf("alias %s: %v %v",handle,ok,e)}
 }
 for _,id:=range []int64{1,2}{
    boosts,e:=countActiveBoostsForPeer(ctx,pool,domain.Peer{Type:domain.PeerTypeChannel,ID:id},1797609602)
    if e!=nil||boosts!=domain.MaxDefaultPremiumBoostLevel{t.Fatalf("boosts %d %v",boosts,e)}
 }
}
