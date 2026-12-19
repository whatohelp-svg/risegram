package rpc

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strconv"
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

func TestFlyAdminUsersDeniesBeforeDataRead(t *testing.T) {
	prev := flyAdmin
	t.Cleanup(func() { flyAdmin = prev })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // Any unauthorized query would fail this test.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	router := &Router{deps: Deps{Users: users, AccountFreeze: &flyAdminTestFreeze{}, Limiter: flyAdminTestLimiter{}}}
	base := "flygram.admin.v1/users"
	ctx := WithUserID(context.Background(), 101)
	cases := []struct {
		ctx  context.Context
		path string
	}{
		{context.Background(), base},
		{WithUserID(context.Background(), 103), base},
		{WithUserID(context.Background(), 103), base + "/1780243204"},
	}
	for _, suffix := range []string{"/", "/01", "/0", "/-1", "/+9", "/9223372036854775808", "/1/2", "/1?before=2", "%2F1", "?id=101", "-extra", "/ 1", "/１２"} {
		cases = append(cases, struct {
			ctx context.Context
			path string
		}{ctx, base+suffix})
	}
	for _, tc := range cases {
		got, err := router.onFlyGramNativeAdmin(tc.ctx, tc.path)
		if _, ok := got.(*tg.HelpDeepLinkInfoEmpty); !ok || err != nil {
			t.Fatalf("invalid or unauthorized request %s was not denied: %T %v", tc.path, got, err)
		}
	}
	if users.calls != 0 {
		t.Fatal("non-owner or invalid cursor reached native account data")
	}
	valid, ok := flyAdminUsersRequest(base + "/9223372036854775807")
	if !ok || valid != 9223372036854775807 {
		t.Fatal("valid canonical max int64 cursor was not recognized")
	}
}

// Use the same HelpGetDeepLinkInfo RPC constructor and dispatcher as Android,
// with a synthetic authenticated connection as in the native wallet tests.
func flyAdminUsersDispatch(t *testing.T, router *Router, path string) string {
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

func TestFlyAdminUsersSyntheticPostgres(t *testing.T) {
	dsn := os.Getenv("FLYGRAM_ADMIN_USERS_TEST_DSN")
	if dsn == "" {
		t.Skip("uses only the disposable PostgreSQL service")
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil || cfg.ConnConfig.Host != "127.0.0.1" || cfg.ConnConfig.Database != "flygram_users_test" || len(cfg.ConnConfig.Fallbacks) != 0 {
		t.Fatal("expected localhost-only synthetic PostgreSQL fixture")
	}
	cfg.MaxConns, cfg.MinConns = 1, 0
	ctx := context.Background()
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	if _, err := pool.Exec(ctx, "CREATE TEMP TABLE users (id bigint PRIMARY KEY,first_name text NOT NULL,last_name text NOT NULL DEFAULT '',phone text NOT NULL DEFAULT 'private-fixture-marker',deleted_at timestamptz,is_bot bool NOT NULL DEFAULT false,support bool NOT NULL DEFAULT false); CREATE TEMP TABLE peer_usernames (username_lower text PRIMARY KEY,username text NOT NULL,peer_type text NOT NULL,peer_id bigint NOT NULL,active bool NOT NULL,editable bool NOT NULL,sort_order int NOT NULL)"); err != nil {
		t.Fatal(err)
	}
	base := domain.UserIDSequenceBase
	for n := int64(1); n <= 23; n++ {
		if _, err := pool.Exec(ctx, "INSERT INTO users(id,first_name,last_name) VALUES($1,$2,'Fixture')", base+n, fmt.Sprintf("User %02d", n)); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := pool.Exec(ctx, "INSERT INTO users(id,first_name,deleted_at,is_bot,support) VALUES($1,'Hidden low system',NULL,false,false),($2,'Hidden bot',NULL,true,false),($3,'Hidden support',NULL,false,true),($4,'Hidden deleted',now(),false,false)", base-1, base+101, base+102, base+103); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, "INSERT INTO peer_usernames (username_lower,username,peer_type,peer_id,active,editable,sort_order) VALUES ('fixturepublic','FixturePublic','user',$1,true,true,1),('hiddeninactive','HiddenInactive','user',$1,false,true,0),('hiddenchannel','HiddenChannel','channel',$1,true,true,0),('hiddenonly','HiddenOnly','user',$2,false,true,0)", base+23, base+22); err != nil {
		t.Fatal(err)
	}
	prev := flyAdmin
	t.Cleanup(func() { flyAdmin = prev })
	flyAdmin.owners, flyAdmin.pool = [2]int64{101, 102}, pool
	router := New(Config{}, Deps{
		Users: &flyAdminTestUsers{user: domain.User{ID: 101}},
		AccountFreeze: &flyAdminTestFreeze{}, Limiter: flyAdminTestLimiter{},
	}, zaptest.NewLogger(t), clock.System)
	path := "flygram.admin.v1/users"
	status := flyAdminUsersDispatch(t, router, "flygram.admin.v1/status")
	var statusData map[string]any
	if json.Unmarshal([]byte(status), &statusData) != nil || statusData["can_read_users"] != true || statusData["can_read_drops"] != true {
		t.Fatalf("capability mismatch: %s", status)
	}
	first := flyAdminUsersDispatch(t, router, path)
	var p, tail flyAdminUsersPage
	if err := json.Unmarshal([]byte(first), &p); err != nil || p.Version != 1 || p.View != "users" || len(p.Items) != 20 || p.NextBefore != strconv.FormatInt(base+4, 10) {
		t.Fatalf("invalid versioned first page: %s %v", first, err)
	}
	for n, row := range p.Items {
		if want := fmt.Sprintf("User %02d Fixture", 23-n); row.DisplayName != want || row.State != "registered" {
			t.Fatalf("unwanted or out-of-order profile: %+v want %s", row, want)
		}
		wantUser := ""
		if n == 0 {
			wantUser = "FixturePublic"
		}
		if row.Username != wantUser {
			t.Fatalf("public username projection mismatch: %+v", row)
		}
	}
	next := flyAdminUsersDispatch(t, router, path+"/"+p.NextBefore)
	if err := json.Unmarshal([]byte(next), &tail); err != nil || len(tail.Items) != 3 || tail.Items[0].DisplayName != "User 03 Fixture" || tail.Items[2].DisplayName != "User 01 Fixture" || tail.NextBefore != "" {
		t.Fatalf("invalid tail page: %s %v", next, err)
	}
	for _, raw := range []string{first, next} {
		if strings.Contains(raw, "Hidden") || strings.Contains(raw, "private-fixture-marker") ||
			strings.Contains(raw, "\"phone\"") || strings.Contains(raw, "\"id\"") || strings.Contains(raw, "\"access_hash\"") {
			t.Fatalf("unexpected identity fields: %s", raw)
		}
	}
	t.Log("native HelpGetDeepLinkInfo users pages are bounded and exclude nonpublic/system values")
}
