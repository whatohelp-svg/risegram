package main

import (
 "context"
 "errors"
 "fmt"
 "net"
 "net/url"
 "os"
 "time"

 "telesrv/internal/otpdelivery"
 "telesrv/internal/otpdelivery/webhook"
)

type untouchedSender struct{}
func (untouchedSender) Deliver(_ context.Context, _ otpdelivery.Request) (otpdelivery.Result,error) {
 return otpdelivery.Result{ProviderMessageID:"ordinary-fixture"},nil
}

func run(args []string) error {
 if len(args)!=3 {return errors.New("expected fixture mode, realm and loopback URL")}
 endpoint,err := url.Parse(args[2])
 if err!=nil || endpoint.Scheme!="http" || endpoint.User!=nil ||
    net.ParseIP(endpoint.Hostname())==nil || !net.ParseIP(endpoint.Hostname()).IsLoopback() {
    return errors.New("fixture sender is loopback-only")
 }
 fresh,err:=webhook.New(webhook.Config{URL:args[2],Secret:"synthetic fixture fresh key, no credentials",Timeout:3*time.Second})
 if err!=nil {return err}
 sender,err:=otpdelivery.NewFlyGramOwnerStageSender(args[0]!="off","88870000123","fresh-42",untouchedSender{},fresh,
  func(_ context.Context)(string,error){return args[1],nil})
 if err!=nil {return err}
 recipient:="+88870000123"
 if args[0]=="ordinary" {recipient="+88870000124"}
 receipt,err:=sender.Deliver(context.Background(),otpdelivery.Request{
  DeliveryID:"native-go-boot-qa", Channel:otpdelivery.ChannelSMS,Purpose:otpdelivery.PurposeLoginSMS,
  Recipient:recipient, Code:"000987", ExpiresAt:time.Now().Add(110*time.Second),
 })
 if err!=nil {return err}
 fmt.Println(receipt.ProviderMessageID)
 return nil
}
func main(){if err:=run(os.Args[1:]);err!=nil {fmt.Fprintln(os.Stderr,err);os.Exit(1)}}
