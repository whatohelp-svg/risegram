package postgres

import (
 "context"
 "errors"
 "os"
 "strings"
 "testing"
 "time"

 "github.com/jackc/pgx/v5/pgxpool"
 "telesrv/internal/app/auth"
 "telesrv/internal/domain"
 "telesrv/internal/otpdelivery"
 "telesrv/internal/store"
 "telesrv/internal/store/memory"
)

type semanticCapture struct{ last otpdelivery.Request }
func (c *semanticCapture) Deliver(_ context.Context,r otpdelivery.Request)(otpdelivery.Result,error){
 c.last=r
 return otpdelivery.Result{ProviderMessageID:"synthetic-loopback-only"},nil
}

func TestFlyGramFreshVerifiedSignupCommit(t *testing.T) {
 const dsn="postgresql://fixture:fixture-only@127.0.0.1:5432/flygram_fresh?sslmode=disable"
 if os.Getenv("FLYGRAM_NATIVE_COMPLETION_QA_DSN")!=dsn{t.Fatal("refusing nonfixture DB")}
 ctx,cancel:=context.WithTimeout(context.Background(),35*time.Second);defer cancel()
 if status,err:=MigrateAndStatus(dsn);err!=nil||status.Empty||status.Dirty{t.Fatalf("migrate fixture: %v",err)}
 pool,err:=pgxpool.New(ctx,dsn)
 if err!=nil{t.Fatal(err)}
 defer pool.Close()
 exec:=func(sql string,args ...any){t.Helper();if _,err:=pool.Exec(ctx,sql,args...);err!=nil{t.Fatal(err)}}
 if _,err:=NewFlyGramFreshSignup(ctx,pool,"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","79869997000","79869997009");err==nil{
    t.Fatal("missing attested bridge schema allowed")
 }
 exec(`CREATE SCHEMA flygram_relaunch; CREATE TABLE flygram_relaunch.realm (singleton boolean PRIMARY KEY CHECK(singleton),generation text NOT NULL);
       INSERT INTO flygram_relaunch.realm VALUES (true,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')`)
 ddl,err:=os.ReadFile(os.Getenv("FLYGRAM_NATIVE_COMPLETION_QA_DDL"))
 if err!=nil{t.Fatal(err)}
 exec(string(ddl))
 s,err:=NewFlyGramFreshSignup(ctx,pool,"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","79869997000","79869997009")
 if err!=nil{t.Fatal(err)}
 keys:=NewAuthKeyStore(pool)
 a:=[8]byte{1,10};foreign:=[8]byte{1,11};outside:=[8]byte{1,12}
 for _,key:=range [][8]byte{a,foreign,outside}{
    var body [256]byte
    body[0]=71
    if err:=keys.Save(ctx,store.AuthKeyData{ID:key,Value:body});err!=nil{t.Fatal(err)}
 }
 capture:=&semanticCapture{}
 svc:=auth.NewService(NewUserStore(pool),NewAuthorizationStore(pool),memory.NewCodeStore(),keys,nil,"unused-development-fixture",
    auth.WithPhoneCodeDelivery(capture,5),auth.WithFlyGramFreshSignupCommitter(s))
 prep:=func(phone,grant string,from [8]byte)(string,otpdelivery.Request){
    t.Helper()
    hash,err:=svc.SendCode(ctx,phone)
    if err!=nil{t.Fatal(err)}
    issued:=capture.last
    if issued.Recipient!=phone||issued.Purpose!=otpdelivery.PurposeLoginSMS||issued.Code==""||issued.DeliveryID==""{
       t.Fatal("unexpected test native delivery")
    }
    if grant!=""{
       if err:=s.RecordAcknowledgedDelivery(ctx,issued,grant,from);err!=nil{t.Fatal(err)}
       if err:=s.RecordAcknowledgedDelivery(ctx,issued,grant,from);err!=nil{t.Fatal("exact persisted ack not idempotent")}
       if err:=s.RecordAcknowledgedDelivery(ctx,issued,grant,[8]byte{123});err==nil{t.Fatal("delivery reassigned to unrelated key")}
    }
    if _,_,needs,err:=svc.SignIn(ctx,domain.Authorization{AuthKeyID:from},phone,hash,issued.Code);err!=nil||!needs{
       t.Fatalf("original OTP verification failed (code not printed): %v",err)
    }
    return hash,issued
 }
 signup:=func(phone,hash string,key [8]byte)(domain.User,error){
    u,_,err:=svc.SignUp(ctx,domain.Authorization{AuthKeyID:key},phone,hash,"Synthetic","Fixture")
    return u,err
 }
 count:=func(sql string,args ...any)int{
   t.Helper();var n int;if err:=pool.QueryRow(ctx,sql,args...).Scan(&n);err!=nil{t.Fatal(err)};return n
 }
 p:="79869997000"
 hash,issued:=prep(p,strings.Repeat("a",64),a)
 out,err:=signup(p,hash,a)
 if err!=nil||out.ID<=0{t.Fatalf("fresh real signup did not commit: %v",err)}
 if count("SELECT count(*) FROM authorizations WHERE user_id=$1 AND auth_key_id=$2",out.ID,authKeyIDToInt64(a))!=1||
    count("SELECT count(*) FROM flygram_relaunch.signup_completions WHERE native_user_id=$1 AND delivery_id=$2",out.ID,issued.DeliveryID)!=1{
    t.Fatal("authorization or receipt not durable")
 }
 if got,err:=s.CommitVerifiedSignup(ctx,domain.Authorization{AuthKeyID:a},domain.User{Phone:p},
      issued.DeliveryID);err!=nil||got.ID!=out.ID{t.Fatalf("idempotent resume failed: %v",err)}
 if _,err:=signup(p,hash,a);err==nil{t.Fatal("one-shot verification replay admitted")}
 p="79869997001"
 hash,_=prep(p,strings.Repeat("b",64),a)
 if _,err:=signup(p,hash,foreign);err==nil{t.Fatal("foreign native session bound")}
 if count("SELECT count(*) FROM users WHERE phone=$1",p)!=0{t.Fatal("failed proof leaked user")}
 p="79869997002"
 hash,_=prep(p,"",a)
 if _,err:=signup(p,hash,a);err==nil{t.Fatal("fresh range signup fell back without grant")}
 p="79869997003"
 hash,_=prep(p,strings.Repeat("c",64),foreign)
 exec("ALTER TABLE flygram_relaunch.signup_completions ADD CONSTRAINT fixture_rollback CHECK (phone<>'79869997003')")
 if _,err:=signup(p,hash,foreign);err==nil{t.Fatal("expected outbox constraint abort")}
 if count("SELECT count(*) FROM users WHERE phone=$1",p)!=0||
    count("SELECT count(*) FROM authorizations WHERE auth_key_id=$1",authKeyIDToInt64(foreign))!=0{
    t.Fatal("receipt failure left a partial account or persisted session")
 }
 p="79869997010"
 hash,_=prep(p,"",outside)
 out,err=signup(p,hash,outside)
 if err!=nil||out.ID<=0||count("SELECT count(*) FROM flygram_relaunch.signup_completions")!=1{
   t.Fatal("original ordinary signup outside block changed")
 }
 receipts,err:=s.PendingReceipts(ctx)
 if err!=nil||len(receipts)!=1||receipts[0].Delivery!=issued.DeliveryID{t.Fatal("outbox relay saw an uncommitted or missing receipt")}
 wrong:=receipts[0];wrong.User++
 if err:=s.AckReceipt(ctx,wrong);err==nil{t.Fatal("mismatched ack changed receipt state")}
 if err:=s.AckReceipt(ctx,receipts[0]);err!=nil{t.Fatalf("receipt ack: %v",err)}
 if rows,err:=s.PendingReceipts(ctx);err!=nil||len(rows)!=0{t.Fatal("acknowledged receipt remained pending")}
 if _,err=s.CommitVerifiedSignup(ctx,domain.Authorization{AuthKeyID:a},domain.User{Phone:p},issued.DeliveryID);
     errors.Is(err,context.DeadlineExceeded)||err==nil{t.Fatal("out-of-range commit not strictly denied")}
}
