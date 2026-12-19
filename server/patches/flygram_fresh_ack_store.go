package postgres
import(
 "context"
 "errors"
 "regexp"
 "time"
 "telesrv/internal/otpdelivery"
)

var trustedGrantID=regexp.MustCompile(`^[a-f0-9]{64}$`)

func(s *FlyGramFreshSignup) Generation()string{return s.generation}

func(s *FlyGramFreshSignup) RequireLiveRealm(ctx context.Context)error{
 var g string
 if err:=s.pool.QueryRow(ctx,`SELECT generation FROM flygram_relaunch.realm WHERE singleton=true`).Scan(&g);err!=nil||g!=s.generation{
   return errors.New("fresh bridge realm unavailable")
 }
 return nil
}

func(s *FlyGramFreshSignup) RecordAcknowledgedDelivery(ctx context.Context,r otpdelivery.Request,grant string,authKey [8]byte)error{
 if !s.HandlesPhone(r.Recipient)||r.Channel!=otpdelivery.ChannelSMS||r.Purpose!=otpdelivery.PurposeLoginSMS||
    !trustedGrantID.MatchString(grant)||!freshOTPDelivery.MatchString(r.DeliveryID)||authKey==([8]byte{})||
    !r.ExpiresAt.After(time.Now()){return errors.New("invalid acknowledged signup delivery")}
 expires:=r.ExpiresAt.Truncate(time.Microsecond)
 key:=authKeyIDToInt64(authKey)
 tx,err:=s.pool.Begin(ctx)
 if err!=nil{return err}
 defer tx.Rollback(ctx)
 var g string
 if err=tx.QueryRow(ctx,`SELECT generation FROM flygram_relaunch.realm WHERE singleton=true FOR SHARE`).Scan(&g);err!=nil||g!=s.generation{
   return errors.New("fresh bridge realm changed")
 }
 if _,err=tx.Exec(ctx,`INSERT INTO flygram_relaunch.signup_grants(generation,grant_id,phone) VALUES($1,$2,$3)
 ON CONFLICT (generation,grant_id) DO NOTHING`,g,grant,r.Recipient);err!=nil{return err}
 var phone string
 if err=tx.QueryRow(ctx,`SELECT phone FROM flygram_relaunch.signup_grants WHERE generation=$1 AND grant_id=$2 FOR UPDATE`,g,grant).Scan(&phone);err!=nil||phone!=r.Recipient{
   return errors.New("fresh bridge grant conflict")
 }
 if _,err=tx.Exec(ctx,`INSERT INTO flygram_relaunch.signup_deliveries(generation,delivery_id,grant_id,auth_key_id,expires_at)
 VALUES($1,$2,$3,$4,$5) ON CONFLICT (generation,delivery_id) DO NOTHING`,g,r.DeliveryID,grant,key,expires);err!=nil{return err}
 var prior string
 var localKey int64
 var deadline time.Time
 if err=tx.QueryRow(ctx,`SELECT grant_id,auth_key_id,expires_at FROM flygram_relaunch.signup_deliveries
 WHERE generation=$1 AND delivery_id=$2 FOR UPDATE`,g,r.DeliveryID).Scan(&prior,&localKey,&deadline);err!=nil||
   prior!=grant||localKey!=key||!deadline.Equal(expires){return errors.New("fresh bridge delivery conflict")}
 return tx.Commit(ctx)
}

type FlyGramFreshReceipt struct{
 Generation string `json:"generation"`
 Grant string `json:"grant_id"`
 Delivery string `json:"delivery_id"`
 Phone string `json:"phone"`
 User int64 `json:"native_user_id"`
}

func(s *FlyGramFreshSignup) PendingReceipts(ctx context.Context)([]FlyGramFreshReceipt,error){
 rows,err:=s.pool.Query(ctx,`SELECT generation,grant_id,delivery_id,phone,native_user_id
 FROM flygram_relaunch.signup_completions WHERE generation=$1 AND relayed_at IS NULL
 AND EXISTS(SELECT 1 FROM flygram_relaunch.realm r WHERE r.singleton AND r.generation=$1)
 ORDER BY completed_at LIMIT 20`,s.generation)
 if err!=nil{return nil,err}
 defer rows.Close()
 var out []FlyGramFreshReceipt
 for rows.Next(){var r FlyGramFreshReceipt;if err:=rows.Scan(&r.Generation,&r.Grant,&r.Delivery,&r.Phone,&r.User);err!=nil{return nil,err};out=append(out,r)}
 return out,rows.Err()
}
func(s *FlyGramFreshSignup) AckReceipt(ctx context.Context,r FlyGramFreshReceipt)error{
 if r.Generation!=s.generation{return errors.New("receipt realm mismatch")}
 tag,err:=s.pool.Exec(ctx,`UPDATE flygram_relaunch.signup_completions SET relayed_at=COALESCE(relayed_at,clock_timestamp())
 WHERE generation=$1 AND grant_id=$2 AND delivery_id=$3 AND phone=$4 AND native_user_id=$5
 AND EXISTS (SELECT 1 FROM flygram_relaunch.realm r WHERE r.singleton AND r.generation=$1)`,r.Generation,r.Grant,r.Delivery,r.Phone,r.User)
 if err!=nil{return err}
 if tag.RowsAffected()!=1{return errors.New("exact committed receipt unavailable")}
 return nil
}
