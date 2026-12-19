package otpdelivery

import (
	"context"
	"errors"
	"testing"
	"time"
)

type qaCapture struct { got []Request; err error }
func (s *qaCapture) Deliver(_ context.Context, r Request) (Result,error) {
	s.got = append(s.got,r)
	return Result{ProviderMessageID:r.DeliveryID},s.err
}

func TestFlyGramOwnerStageSeam(t *testing.T) {
	old, fresh := &qaCapture{}, &qaCapture{}
	seen := 0
	current := "verified-fresh-fixture"
	var lookupErr error
	lookup := func(_ context.Context) (string,error) {seen++; return current,lookupErr}
	phone := "88871230000"
	ctx := context.Background()
	want := Request{Channel:ChannelSMS, Purpose:PurposeLoginSMS, Recipient:"+"+phone,
		Code:"000987", DeliveryID:"synthetic", ExpiresAt:time.Now().Add(time.Minute)}
	off, err := NewFlyGramOwnerStageSender(false, "", "", old, nil, nil)
	if err != nil || off != old { t.Fatal("disabled path replaced ordinary sender") }
	if _,err := NewFlyGramOwnerStageSender(true,phone,current,old,fresh,nil); err == nil {t.Fatal("missing realm verifier")}
	s,err := NewFlyGramOwnerStageSender(true,phone,current,old,fresh,lookup)
	if err != nil {t.Fatal(err)}
	for _,req := range []Request{
		{Channel:ChannelSMS,Purpose:PurposeLoginSMS,Recipient:"+88871230001"},
		{Channel:ChannelSMS,Purpose:PurposeChangePhone,Recipient:want.Recipient},
		{Channel:ChannelEmail,Purpose:PurposeLoginEmail,Recipient:"fixture@example.invalid"},
	} { if _,err := s.Deliver(ctx,req); err != nil {t.Fatal(err)} }
	if len(old.got)!=3 || seen!=0 {t.Fatal("ordinary traffic reached selector verifier")}
	if ack,err := s.Deliver(ctx,want); err!=nil || ack.ProviderMessageID!=want.DeliveryID ||
		len(fresh.got)!=1 || fresh.got[0]!=want {t.Fatal("fresh request not passed intact")}
	current = "previous-realm-fixture"
	if _,err := s.Deliver(ctx,want); err==nil {t.Fatal("wrong realm passed")}
	current,lookupErr = "verified-fresh-fixture", errors.New("fresh database unavailable")
	if _,err := s.Deliver(ctx,want); err==nil {t.Fatal("failed lookup passed")}
	if len(old.got)!=3 || len(fresh.got)!=1 {t.Fatal("unproved owner request reached a provider")}
	lookupErr=nil; fresh.err = errors.New("transport-ambiguous")
	if _,err := s.Deliver(ctx,want); !errors.Is(err,fresh.err) || len(old.got)!=3 {
		t.Fatal("fresh provider error was replaced or rerouted")
	}
}
