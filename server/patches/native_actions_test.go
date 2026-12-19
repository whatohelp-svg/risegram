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
