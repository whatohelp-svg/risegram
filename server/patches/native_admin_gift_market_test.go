package rpc

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"testing"

	"github.com/iamxvbaba/td/bin"
	"github.com/iamxvbaba/td/clock"
	"github.com/iamxvbaba/td/tg"
	"github.com/iamxvbaba/td/tlprofile"
	"github.com/jackc/pgx/v5/pgxpool"
	"go.uber.org/zap/zaptest"

	"telesrv/internal/domain"
)

func TestFlyAdminGiftMarketDeniesBeforeDataRead(t *testing.T) {
	prev := flyAdmin
	t.Cleanup(func() { flyAdmin = prev })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool)
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	router := &Router{deps: Deps{Users: users, AccountFreeze: &flyAdminTestFreeze{}, Limiter: flyAdminTestLimiter{}}}
	const path = "flygram.admin.v1/gift-market"
	assertEmpty := func(ctx context.Context, candidate string) {
		t.Helper()
		got, err := router.onFlyGramNativeAdmin(ctx, candidate)
		if _, ok := got.(*tg.HelpDeepLinkInfoEmpty); !ok || err != nil {
			t.Fatalf("invalid or unauthorized path %q reached the aggregate: %T %v", candidate, got, err)
		}
	}
	assertEmpty(context.Background(), path)
	assertEmpty(WithUserID(context.Background(), 103), path)
	for _, suffix := range []string{"/", "/1", "?user_id=101", "%2F0", "-extra", ".json", "#1"} {
		assertEmpty(WithUserID(context.Background(), 101), path+suffix)
	}
	if users.calls != 0 {
		t.Fatal("non-owner or invalid route reached the native user store")
	}
}

// Use the same HelpGetDeepLinkInfo RPC constructor and dispatcher as Android,
// with a synthetic authenticated connection as in the native wallet tests.
func flyAdminGiftMarketDispatch(t *testing.T, router *Router, path string) string {
	t.Helper()
	req := &tg.HelpGetDeepLinkInfoRequest{Path: path}
	var body bin.Buffer
	if err := req.Encode(&body); err != nil {
		t.Fatal(err)
	}
	admitted, err := router.AdmitLayer(tlprofile.Profile230, &body, tlprofile.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	ctx := WithAuthKeyID(WithUserID(context.Background(), 101), [8]byte{1})
	result, method, err := router.DispatchAdmitted(ctx, [8]byte{1}, 1, 0, 1, admitted)
	if err != nil {
		t.Fatalf("dispatch %v: %v", method, err)
	}
	var out bin.Buffer
	if err := result.Encode(&out); err != nil {
		t.Fatal(err)
	}
	decoded, err := tlprofile.DecodeObject(tlprofile.Profile230, &out, tlprofile.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	info, ok := decoded.(*tg.HelpDeepLinkInfo)
	if !ok {
		t.Fatalf("wrong response type: %T", decoded)
	}
	return info.Message
}

func TestFlyAdminGiftMarketSyntheticPostgres(t *testing.T) {
	dsn := os.Getenv("FLYGRAM_ADMIN_GIFT_MARKET_TEST_DSN")
	if dsn == "" {
		t.Skip("uses only disposable PostgreSQL")
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil || cfg.ConnConfig.Host != "127.0.0.1" ||
		cfg.ConnConfig.Database != "flygram_gift_market_test" || len(cfg.ConnConfig.Fallbacks) != 0 {
		t.Fatal("expected localhost-only synthetic PostgreSQL")
	}
	cfg.MaxConns, cfg.MinConns = 1, 0
	ctx := context.Background()
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	if _, err := pool.Exec(ctx, "CREATE TEMP TABLE star_gift_listings (suspended bool NOT NULL, seller_peer_id bigint DEFAULT 999999, amount bigint DEFAULT 424242); CREATE TEMP TABLE star_gift_offers (status text NOT NULL, expires_at int NOT NULL, buyer_user_id bigint DEFAULT 888888)"); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, "INSERT INTO star_gift_listings(suspended) VALUES(false),(false),(true); INSERT INTO star_gift_offers(status,expires_at) VALUES ('pending', FLOOR(EXTRACT(EPOCH FROM statement_timestamp()))+1000),('pending', FLOOR(EXTRACT(EPOCH FROM statement_timestamp()))-1000),('accepted', FLOOR(EXTRACT(EPOCH FROM statement_timestamp()))+1000),('cancelled', FLOOR(EXTRACT(EPOCH FROM statement_timestamp()))+1000)"); err != nil {
		t.Fatal(err)
	}
	prev := flyAdmin
	t.Cleanup(func() { flyAdmin = prev })
	flyAdmin.owners, flyAdmin.pool = [2]int64{101, 102}, pool
	router := New(Config{}, Deps{
		Users: &flyAdminTestUsers{user: domain.User{ID: 101}},
		AccountFreeze: &flyAdminTestFreeze{}, Limiter: flyAdminTestLimiter{},
	}, zaptest.NewLogger(t), clock.System)

	const statusPath = "flygram.admin.v1/status"
	var status map[string]any
	raw := flyAdminGiftMarketDispatch(t, router, statusPath)
	if json.Unmarshal([]byte(raw), &status) != nil || status["can_read_gift_market"] != true || status["can_read_drops"] != true {
		t.Fatalf("capabilities mismatched: %s", raw)
	}
	const marketPath = "flygram.admin.v1/gift-market"
	raw = flyAdminGiftMarketDispatch(t, router, marketPath)
	want := flyAdminGiftMarketView{Version: 1, View: "gift_market", ActiveListings: 2, SuspendedListings: 1, OpenOffers: 1}
	var got flyAdminGiftMarketView
	var exact map[string]any
	if err := json.Unmarshal([]byte(raw), &got); err != nil || got != want {
		t.Fatalf("aggregate mismatch: %+v versus %+v (%v)", got, want, err)
	}
	if json.Unmarshal([]byte(raw), &exact) != nil || len(exact) != 5 ||
		strings.Contains(raw, "424242") || strings.Contains(raw, "999999") || strings.Contains(raw, "888888") {
		t.Fatalf("non-aggregate fields disclosed: %s", raw)
	}
	if _, err := pool.Exec(ctx, "TRUNCATE star_gift_listings, star_gift_offers"); err != nil {
		t.Fatal(err)
	}
	raw = flyAdminGiftMarketDispatch(t, router, marketPath)
	empty := flyAdminGiftMarketView{Version: 1, View: "gift_market"}
	if err := json.Unmarshal([]byte(raw), &got); err != nil || got != empty {
		t.Fatalf("empty market should contain three zero counts: %s (%v)", raw, err)
	}
	t.Log("native gift-market endpoint counted active/suspended listings and only pending unexpired offers")
}
