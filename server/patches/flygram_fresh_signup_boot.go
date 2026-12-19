package main

import (
 "context"
 "errors"
 "net/url"
 "os"
 "strings"
 "time"

 "github.com/jackc/pgx/v5"
 "github.com/jackc/pgx/v5/pgxpool"
 "telesrv/internal/store/postgres"
)

const freshCompletionPath=freshRoot+"/native-delivery"

func validateFreshCompletionBoot(ctx context.Context,dsn,provider,endpoint,secret string)error{
 if os.Getenv("FLYGRAM_FRESH_NATIVE_COMPLETION")!="1"{return nil}
 cfg,err:=pgx.ParseConfig(dsn)
 newEndpoint,newSecret:=os.Getenv("FLYGRAM_FRESH_ORDINARY_OTP_URL"),os.Getenv("FLYGRAM_FRESH_ORDINARY_OTP_KEY")
 target,targetErr:=url.Parse(newEndpoint)
 if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT")!="1"||err!=nil||cfg.Database!="flygram_fresh"||
    cfg.TLSConfig==nil||cfg.TLSConfig.InsecureSkipVerify||len(cfg.Fallbacks)!=0||
    provider!="webhook"||len([]byte(newSecret))<32||newSecret!=strings.TrimSpace(newSecret)||strings.TrimSpace(secret)==newSecret||endpoint==newEndpoint||targetErr!=nil||target.Scheme!="https"||target.Hostname()==""||
    target.User!=nil||target.RawQuery!=""||target.Fragment!=""||target.Path!=freshCompletionPath {
   return errors.New("fresh signup completion requires independently verified fresh database and HTTPS OTP transport")
 }
 bounded,cancel:=context.WithTimeout(ctx,4*time.Second);defer cancel()
 db,err:=pgx.ConnectConfig(bounded,cfg)
 if err!=nil{return errors.New("fresh completion pre-migration database unavailable")}
 defer db.Close(bounded)
 var known string
 if err:=db.QueryRow(bounded,"SELECT generation FROM flygram_relaunch.realm WHERE singleton=true").Scan(&known);err!=nil||
   known==""||known!=os.Getenv("FLYGRAM_FRESH_REALM_GENERATION"){return errors.New("fresh completion generation not verified before migrations")}
 return nil
}

func freshCompletionStore(ctx context.Context,pool *pgxpool.Pool)(*postgres.FlyGramFreshSignup,error){
 if os.Getenv("FLYGRAM_FRESH_NATIVE_COMPLETION")!="1"{return nil,nil}
 s,err:=postgres.NewFlyGramFreshSignup(ctx,pool,os.Getenv("FLYGRAM_FRESH_REALM_GENERATION"),
   os.Getenv("FLYGRAM_FRESH_BLOCK_LOW"),os.Getenv("FLYGRAM_FRESH_BLOCK_HIGH"))
 if err!=nil{return nil,err}
 return s,nil
}
