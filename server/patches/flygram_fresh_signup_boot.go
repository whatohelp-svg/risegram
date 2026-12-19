package main

import (
 "context"
 "errors"
 "net/url"
 "os"
 "time"

 "github.com/jackc/pgx/v5"
 "github.com/jackc/pgx/v5/pgxpool"
 "telesrv/internal/app/auth"
 "telesrv/internal/store/postgres"
)

const freshCompletionPath="/internal/flygram-fresh-ordinary/v1/native-delivery"

func validateFreshCompletionBoot(ctx context.Context,dsn,provider,endpoint,secret string)error{
 if os.Getenv("FLYGRAM_FRESH_NATIVE_COMPLETION")!="1"{return nil}
 cfg,err:=pgx.ParseConfig(dsn)
 target,targetErr:=url.Parse(endpoint)
 if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT")!="1"||err!=nil||cfg.Database!="flygram_fresh"||
    cfg.TLSConfig==nil||cfg.TLSConfig.InsecureSkipVerify||len(cfg.Fallbacks)!=0||
    provider!="webhook"||len(secret)<32||targetErr!=nil||target.Scheme!="https"||target.Hostname()==""||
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

func freshCompletionStore(ctx context.Context,pool *pgxpool.Pool)(auth.FlyGramFreshSignupCommitter,error){
 if os.Getenv("FLYGRAM_FRESH_NATIVE_COMPLETION")!="1"{return nil,nil}
 s,err:=postgres.NewFlyGramFreshSignup(ctx,pool,os.Getenv("FLYGRAM_FRESH_REALM_GENERATION"),
   os.Getenv("FLYGRAM_FRESH_BLOCK_LOW"),os.Getenv("FLYGRAM_FRESH_BLOCK_HIGH"))
 if err!=nil{return nil,err}
 return s,nil
}
