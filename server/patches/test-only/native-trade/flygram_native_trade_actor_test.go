package rpc

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"testing"
)

type flyGramFixtureMutation struct {
	TradeID string `json:"trade_id"`
	Revision int32 `json:"revision"`
}

var errFlyGramFixtureUnauthorized = errors.New("native actor required")
var errFlyGramFixtureBadPayload = errors.New("bad fixture trade payload")

// Typed test checkpoint only. The actual router identity, auth key and
// session metadata are inputs from the native transport context, never wire
// fields. No RPC constructor or dispatch registration is added here.
func (r *Router) flyGramFixtureMutate(ctx context.Context, raw []byte, action func(int64, flyGramFixtureMutation) error) error {
	key, keyOK := AuthKeyIDFrom(ctx)
	session, sessionOK := SessionIDFrom(ctx)
	if !keyOK || key == ([8]byte{}) || !sessionOK || session == 0 {
		return errFlyGramFixtureUnauthorized
	}
	uid, ok, err := r.currentUserID(ctx)
	if err != nil || !ok || uid <= 0 {
		return errFlyGramFixtureUnauthorized
	}
	if len(raw) == 0 || len(raw) > 512 {
		return errFlyGramFixtureBadPayload
	}
	var input flyGramFixtureMutation
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if d.Decode(&input) != nil || d.Decode(new(any)) != io.EOF || input.TradeID == "" || input.Revision <= 0 {
		return errFlyGramFixtureBadPayload
	}
	return action(uid, input)
}

func TestFlyGramTradeNativeTransportActorFixture(t *testing.T) {
	r := newWalletTransferRouter(t, &walletTransferGifts{})
	ctx := context.Background()
	actor := WithUserID(ctx, 42)
	key := WithAuthKeyID(actor, [8]byte{1})
	transport := WithSessionID(key, 9)
	var writes int
	action := func(id int64, input flyGramFixtureMutation) error {
		writes++
		if id != 42 || input.TradeID != "test-trade" || input.Revision != 3 {
			t.Fatalf("native actor or typed revision lost: %d %+v", id, input)
		}
		return nil
	}
	valid := []byte("{\"trade_id\":\"test-trade\",\"revision\":3}")
	for _, missing := range []context.Context{ctx, actor, key, WithSessionID(actor, 9)} {
		if err := r.flyGramFixtureMutate(missing, valid, action); !errors.Is(err, errFlyGramFixtureUnauthorized) {
			t.Fatalf("fixture allowed missing transport identity: %v", err)
		}
	}
	for _, body := range []string{
		"{\"trade_id\":\"test-trade\",\"revision\":3,\"actor_id\":7}",
		"{\"trade_id\":\"test-trade\",\"revision\":3}{}",
		"{\"trade_id\":\"test-trade\",\"revision\":0}",
	} {
		if err := r.flyGramFixtureMutate(transport, []byte(body), action); !errors.Is(err, errFlyGramFixtureBadPayload) {
			t.Fatalf("fixture allowed forged or malformed body: %v", err)
		}
	}
	if writes != 0 {
		t.Fatal("denied payload reached application logic")
	}
	if err := r.flyGramFixtureMutate(transport, valid, action); err != nil || writes != 1 {
		t.Fatalf("authenticated typed intent not dispatched once: %v writes=%d", err, writes)
	}
}
