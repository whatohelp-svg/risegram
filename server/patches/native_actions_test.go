package rpc

import (
	"context"
	"testing"
)

func TestFlyUpdateNames(t *testing.T) {
	if got := flyUpdateText("RiseGram • RiseIris @RiseIrisBot https://t.me/RiseGram"); got != "FlyGram • FlyIris @RiseIrisBot https://t.me/RiseGram" {
		t.Fatal(got)
	}
}
func TestFlyActionUnavailableByDefault(t *testing.T) {
	var r Router
	for _, op := range []string{"draft", "publish", "pause", "drafts", "audit", "trades", "trade", "approve", "reject"} {
		if data, e := r.flyAction(context.Background(), `{"action":"`+op+`"}`); e == nil || data != nil {
			t.Fatal(op)
		}
	}
}

func TestFlyActionDeniesOtherUsersWithFlagsEnabled(t *testing.T) {
	old := flyAdmin
	defer func() { flyAdmin = old; flyWrites = false; flyTrades = false }()
	flyAdmin.owners = [2]int64{101, 102}
	flyWrites = true
	flyTrades = true
	r := &Router{deps: Deps{Limiter: flyAdminTestLimiter{}}}
	for _, op := range []string{"draft", "publish", "pause", "drafts", "audit", "trades", "trade", "approve", "reject"} {
		if data, e := r.flyAction(WithUserID(context.Background(), 103), `{"action":"`+op+`","uid":101}`); e == nil || data != nil {
			t.Fatal(op)
		}
	}
}
