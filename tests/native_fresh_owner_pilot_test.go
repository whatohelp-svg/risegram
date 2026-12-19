package main

import (
 "context"
 "errors"
 "testing"
 "telesrv/internal/otpdelivery"
)

type pilotSink struct { calls int }
func(s *pilotSink)Deliver(_ context.Context,_ otpdelivery.Request)(otpdelivery.Result,error){
 s.calls++
 return otpdelivery.Result{ProviderMessageID:"safe-fixture"},nil
}
func TestFreshPilotDefaultAndOwnerOnly(t *testing.T){
 ctx:=context.Background()
 t.Setenv("FLYGRAM_FRESH_OWNER_ONLY_PILOT","")
 if err:=proveFreshOwnerPilotBeforeMigrations(ctx,"invalid",false);err!=nil {t.Fatal("disabled preflight accessed DB")}
 original:=&pilotSink{}
 if got,err:=setupFreshOwnerPilot(ctx,original,nil,false);err!=nil || got!=original {t.Fatal("default changed")}
 t.Setenv("FLYGRAM_FRESH_OWNER_ONLY_PILOT","1")
 t.Setenv("FLYGRAM_CLEAN_RELAUNCH_BOOT","")
 if _,err:=setupFreshOwnerPilot(ctx,original,nil,false);err==nil {t.Fatal("old-realm boot not denied")}
 t.Setenv("FLYGRAM_CLEAN_RELAUNCH_BOOT","1")
 t.Setenv("FLYGRAM_FRESH_REALM_GENERATION","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
 if err:=proveFreshOwnerPilotBeforeMigrations(ctx,"postgresql://fixture@127.0.0.1/legacy?sslmode=disable",false);err==nil {t.Fatal("old insecure destination reached migration boundary")}
 fresh:=&pilotSink{}
 allowed:=false
 calls:=0
 s:=freshOwnerPilotSender{phone:"88870000123",generation:"fixture",downstream:fresh,check:func(_ context.Context,g string)error{
   calls++
   if !allowed||g!="fixture"{return errors.New("fixture realm not verified")}
   return nil
 }}
 request:=otpdelivery.Request{Recipient:"+88870000124",Channel:otpdelivery.ChannelSMS,Purpose:otpdelivery.PurposeLoginSMS}
 if _,err:=s.Deliver(ctx,request);err==nil || fresh.calls!=0 || calls!=0 {t.Fatal("ordinary pilot signup was not denied")}
 request.Recipient="+88870000123"
 if _,err:=s.Deliver(ctx,request);err==nil||fresh.calls!=0 {t.Fatal("wrong realm not denied")}
 allowed=true
 if _,err:=s.Deliver(ctx,request);err!=nil||fresh.calls!=1||original.calls!=0 {t.Fatal("fresh owner routing failed")}
}
