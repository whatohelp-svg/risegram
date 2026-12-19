package main

import (
 "context"
 "errors"
 "net/url"
 "os"
 "regexp"
 "strings"
 "time"

 "github.com/jackc/pgx/v5"
 "github.com/jackc/pgx/v5/pgxpool"
 "telesrv/internal/otpdelivery"
 "telesrv/internal/otpdelivery/webhook"
)

var pilotPhone = regexp.MustCompile(`^[0-9]{7,20}$`)
var pilotRealm = regexp.MustCompile(`^[0-9a-f]{32}$`)

type freshOwnerPilotSender struct {
 phone string
 generation string
 check func(context.Context,string) error
 downstream otpdelivery.Sender
}

func (s *freshOwnerPilotSender) Deliver(ctx context.Context,r otpdelivery.Request)(otpdelivery.Result,error){
 // Pilot native realm is owner-only. Never send another fresh user's request to
 // the pre-transition provider even when the caller supplies that owner's ID.
 if r.Channel!=otpdelivery.ChannelSMS || r.Purpose!=otpdelivery.PurposeLoginSMS ||
    strings.TrimPrefix(r.Recipient,"+")!=s.phone {
    return otpdelivery.Result{},errors.New("ordinary SMS login is not enabled on the fresh owner pilot")
 }
 if err:=s.check(ctx,s.generation);err!=nil{return otpdelivery.Result{},err}
 return s.downstream.Deliver(ctx,r)
}

func setupFreshOwnerPilot(ctx context.Context,legacy otpdelivery.Sender,pool *pgxpool.Pool, emailLogin bool)(otpdelivery.Sender,error){
 if os.Getenv("FLYGRAM_FRESH_OWNER_ONLY_PILOT")!="1"{return legacy,nil}
 // Do not reconfigure the old native process. This must be an entirely separate
 // clean realm with its own Redis, blob storage, transport and destination.
 if emailLogin || os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT")!="1"{return nil,errors.New("fresh pilot needs clean native boot")}
 generation,phone:=os.Getenv("FLYGRAM_FRESH_REALM_GENERATION"),os.Getenv("FLYGRAM_FRESH_OWNER_PHONE_DIGITS")
 endpoint,key:=os.Getenv("FLYGRAM_FRESH_OWNER_OTP_URL"),os.Getenv("FLYGRAM_FRESH_OWNER_OTP_KEY")
 parsed,err:=url.Parse(endpoint)
 if err!=nil || parsed.Scheme!="https" || parsed.Hostname()=="" || parsed.User!=nil ||
    parsed.Path!="/internal/flygram-fresh-owner/v1/native-delivery" || parsed.RawQuery!="" ||
    parsed.Fragment!="" || len(key)<32 || key==os.Getenv("TELESRV_OTP_WEBHOOK_SECRET") ||
    !pilotRealm.MatchString(generation) || !pilotPhone.MatchString(phone) {
    return nil,errors.New("invalid fresh owner pilot config")
 }
 check:=func(parent context.Context,want string)error{
    bounded,cancel:=context.WithTimeout(parent,2*time.Second);defer cancel()
    var db,seen string
    if err:=pool.QueryRow(bounded,
      "SELECT current_database(),generation FROM flygram_relaunch.realm WHERE singleton=true").Scan(&db,&seen);err!=nil ||
      db!="flygram_fresh" || seen!=want{return errors.New("fresh native realm could not be independently proved")}
    return nil
 }
 if err:=check(ctx,generation);err!=nil{return nil,err}
 s,err:=webhook.New(webhook.Config{URL:endpoint,Secret:key,Timeout:8*time.Second})
 if err!=nil{return nil,errors.New("could not initialize fresh OTP delivery")}
 return &freshOwnerPilotSender{phone:phone,generation:generation,check:check,downstream:s},nil
}

func proveFreshOwnerPilotBeforeMigrations(ctx context.Context,dsn string,emailLogin bool)error{
 if os.Getenv("FLYGRAM_FRESH_OWNER_ONLY_PILOT")!="1"{return nil}
 generation:=os.Getenv("FLYGRAM_FRESH_REALM_GENERATION")
 if emailLogin || os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT")!="1" || !pilotRealm.MatchString(generation) {
    return errors.New("fresh pilot configuration has not proved clean owner-only boot")
 }
 config,err:=pgx.ParseConfig(dsn)
 if err!=nil || config.Database!="flygram_fresh" || config.TLSConfig==nil ||
    config.TLSConfig.InsecureSkipVerify || len(config.Fallbacks)!=0 {
    return errors.New("fresh pilot needs exact certificate-verified database")
 }
 bounded,cancel:=context.WithTimeout(ctx,4*time.Second);defer cancel()
 conn,err:=pgx.ConnectConfig(bounded,config)
 if err!=nil{return errors.New("fresh native database could not be proved before migrations")}
 defer conn.Close(bounded)
 var db,observed string
 err=conn.QueryRow(bounded,"SELECT current_database(),generation FROM flygram_relaunch.realm WHERE singleton=true").Scan(&db,&observed)
 if err!=nil || db!="flygram_fresh" || observed!=generation {
    return errors.New("fresh generation marker could not be proved before migrations")
 }
 return nil
}
