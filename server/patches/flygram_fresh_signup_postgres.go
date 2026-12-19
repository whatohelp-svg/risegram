package postgres

import (
 "context"
 "errors"
 "regexp"
 "strconv"

 "github.com/jackc/pgx/v5"
 "github.com/jackc/pgx/v5/pgxpool"
 "telesrv/internal/domain"
)

var freshSignupScope = regexp.MustCompile(`^7986[0-9]{7}$`)
var freshSignupGeneration = regexp.MustCompile(`^[a-f0-9]{32}$`)
var freshOTPDelivery = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)

type FlyGramFreshSignup struct{
 pool *pgxpool.Pool
 generation,low,high string
}

func NewFlyGramFreshSignup(ctx context.Context,pool *pgxpool.Pool,generation,low,high string)(*FlyGramFreshSignup,error){
 if pool==nil || !freshSignupGeneration.MatchString(generation)||!freshSignupScope.MatchString(low)||
    !freshSignupScope.MatchString(high)||low>high {
    return nil,errors.New("invalid fresh signup scope")
 }
 lowN,_:=strconv.ParseInt(low,10,64);highN,_:=strconv.ParseInt(high,10,64)
 if highN-lowN>=100000 {return nil,errors.New("fresh signup range too large")}
 s:=&FlyGramFreshSignup{pool,generation,low,high}
 var actualDB,actualGen string
 var grant,delivery,completion bool
 err:=pool.QueryRow(ctx,`SELECT current_database(),generation,
       to_regclass('flygram_relaunch.signup_grants') IS NOT NULL,
       to_regclass('flygram_relaunch.signup_deliveries') IS NOT NULL,
       to_regclass('flygram_relaunch.signup_completions') IS NOT NULL
     FROM flygram_relaunch.realm WHERE singleton=true`).Scan(&actualDB,&actualGen,&grant,&delivery,&completion)
 if err!=nil||actualDB!="flygram_fresh"||actualGen!=generation||!grant||!delivery||!completion {
    return nil,errors.New("fresh signup realm/receipt schema is not proved")
 }
 return s,nil
}

func (s *FlyGramFreshSignup) HandlesPhone(phone string)bool {
 return s!=nil && freshSignupScope.MatchString(phone) && phone>=s.low && phone<=s.high
}

func (s *FlyGramFreshSignup) CommitVerifiedSignup(ctx context.Context,a domain.Authorization,u domain.User,delivery string)(out domain.User, err error) {
 if !s.HandlesPhone(u.Phone)||u.ID!=0||a.UserID!=0||a.AuthKeyID==([8]byte{})||!freshOTPDelivery.MatchString(delivery) {
    return out,errors.New("invalid fresh signup completion")
 }
 key:=authKeyIDToInt64(a.AuthKeyID)
 tx,err:=s.pool.Begin(ctx)
 if err!=nil{return out,err}
 defer tx.Rollback(ctx)
 var actualGen string
 if err=tx.QueryRow(ctx,`SELECT generation FROM flygram_relaunch.realm WHERE singleton=true FOR SHARE`).Scan(&actualGen);err!=nil ||
    actualGen!=s.generation { return out,errors.New("fresh signup generation changed") }
 // The trusted native sender stages the exact delivery after verified outbound
 // acceptance. It records the originating permanent native key locally, not in the webhook.
 var grant string
 var issueKey int64
 var usable bool
 if err=tx.QueryRow(ctx,`SELECT g.grant_id,d.auth_key_id,d.expires_at>clock_timestamp()
   FROM flygram_relaunch.signup_grants g JOIN flygram_relaunch.signup_deliveries d
     ON d.generation=g.generation AND d.grant_id=g.grant_id
   WHERE g.generation=$1 AND g.phone=$2 AND d.delivery_id=$3
   FOR UPDATE OF g,d`,s.generation,u.Phone,delivery).Scan(&grant,&issueKey,&usable);err!=nil||issueKey!=key{
    return out,errors.New("exact fresh signup delivery not proved")
 }
 var userID,pastKey int64
 var pastDelivery,pastPhone string
 err=tx.QueryRow(ctx,`SELECT native_user_id,auth_key_id,delivery_id,phone
 FROM flygram_relaunch.signup_completions WHERE generation=$1 AND grant_id=$2`,s.generation,grant).
  Scan(&userID,&pastKey,&pastDelivery,&pastPhone)
 if err==nil {
   if pastKey!=key || pastDelivery!=delivery||pastPhone!=u.Phone {
      return out,errors.New("fresh signup grant already consumed")
   }
   return readBoundFreshSignup(ctx,tx,userID,key,u.Phone)
 }
 if !errors.Is(err,pgx.ErrNoRows) || !usable{return out,errors.New("fresh signup delivery is not usable")}
 users:=NewUserStore(tx)
 out,err=users.Create(ctx,u)
 if err!=nil{return domain.User{},err}
 a.UserID=out.ID
 // Existing PostgreSQL Bind uses its normal permanent-key checks, lock order,
 // and persisted update baseline. The injected transaction is a savepoint.
 if err=NewAuthorizationStore(tx).Bind(ctx,a);err!=nil{return domain.User{},err}
 if _,err=readBoundFreshSignup(ctx,tx,out.ID,key,u.Phone);err!=nil{return domain.User{},err}
 if _,err=tx.Exec(ctx,`INSERT INTO flygram_relaunch.signup_completions
 (generation,grant_id,delivery_id,native_user_id,phone,auth_key_id)
 VALUES($1,$2,$3,$4,$5,$6)`,s.generation,grant,delivery,out.ID,u.Phone,key);err!=nil{
    return domain.User{},err
 }
 if err=tx.Commit(ctx);err!=nil{return domain.User{},err}
 return out,nil
}

func readBoundFreshSignup(ctx context.Context,tx pgx.Tx,userID,key int64,phone string)(domain.User,error) {
 var active bool
 if err:=tx.QueryRow(ctx,`SELECT EXISTS(SELECT 1 FROM public.authorizations a JOIN public.auth_keys k
 ON k.auth_key_id=a.auth_key_id JOIN public.users u ON u.id=a.user_id
 WHERE a.auth_key_id=$1 AND a.user_id=$2 AND NOT a.password_pending
 AND k.expires_at=0 AND u.deleted_at IS NULL AND u.phone=$3)`,key,userID,phone).Scan(&active);err!=nil||!active{
   return domain.User{},errors.New("fresh signup persisted native authorization not proved")
 }
 u,found,err:=NewUserStore(tx).ByID(ctx,userID)
 if err!=nil||!found||u.Bot||u.Phone!=phone{return domain.User{},errors.New("fresh signup native user not proved")}
 return u,nil
}
