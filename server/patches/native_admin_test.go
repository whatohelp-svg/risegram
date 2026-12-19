package rpc

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/domain"
)

func TestFlyAdminExactTwoOwners(t *testing.T) {
	for _, raw := range []string{"", "101", "101,101", "101,102,103", "0,101", "-1,101", "101,+102", "101,0102", "101,9223372036854775808"} {
		if got := parseFlyAdminOwners(raw); got != ([2]int64{}) {
			t.Fatalf("%q configured invalid owners", raw)
		}
	}
	owners := parseFlyAdminOwners(" 101, 102 ")
	if flyAdminSlot(owners, 101, true) != 1 || flyAdminSlot(owners, 102, true) != 2 ||
		flyAdminSlot(owners, 101, false) != 0 || flyAdminSlot(owners, 103, true) != 0 {
		t.Fatal("incorrect capability")
	}
}

func TestFlyAdminFixedRoutes(t *testing.T) {
	for _, path := range []string{"flygram.admin.v1/status/101", "flygram.admin.v1/drops/101/102", "flygram.admin.v1/drops/00", "flygram.admin.v1/drops?user_id=101", "flygram.admin.v1/grant", "flygram.admin.v1/drops/-1"} {
		if _, _, ok := flyAdminRequest(path); ok {
			t.Fatalf("%q was accepted", path)
		}
	}
	if view, before, ok := flyAdminRequest("flygram.admin.v1/drops/204"); !ok || view != "drops" || before != 204 {
		t.Fatal("valid cursor should parse")
	}
}

type flyAdminTestUsers struct {
	UsersService
	user  domain.User
	calls int
}

func (fake *flyAdminTestUsers) ByID(_ context.Context, viewer, target int64) (domain.User, bool, error) {
	fake.calls++
	return fake.user, viewer == target, nil
}

type flyAdminTestFreeze struct {
	frozen bool
}

func (f *flyAdminTestFreeze) AccountFreeze(context.Context, int64) (domain.AccountFreeze, bool, error) {
	return domain.AccountFreeze{Frozen: f.frozen}, f.frozen, nil
}

type flyAdminTestLimiter struct {
	RateLimiter
}

func (flyAdminTestLimiter) AllowN(context.Context, string, int, int, time.Duration) (bool, int, error) {
	return true, 0, nil
}

func TestFlyAdminGateFromConnectionPrincipal(t *testing.T) {
	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // Status path never queries PostgreSQL.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	freeze := &flyAdminTestFreeze{}
	router := &Router{deps: Deps{Users: users, AccountFreeze: freeze, Limiter: flyAdminTestLimiter{}}}
	path := "flygram.admin.v1/status"

	assertEmpty := func(ctx context.Context, path string) {
		t.Helper()
		got, err := router.onFlyGramNativeAdmin(ctx, path)
		if _, empty := got.(*tg.HelpDeepLinkInfoEmpty); !empty || err != nil {
			t.Fatalf("wanted denied/empty, got %T, %v", got, err)
		}
	}
	assertEmpty(context.Background(), path)
	assertEmpty(WithUserID(context.Background(), 103), path)
	assertEmpty(WithUserID(context.Background(), 101), path+"/102")
	if users.calls != 0 {
		t.Fatal("denied principal or invalid path reached the user store")
	}
	ctx := WithUserID(context.Background(), 101)
	got, err := router.onFlyGramNativeAdmin(ctx, path)
	info, ok := got.(*tg.HelpDeepLinkInfo)
	var data struct {
		Version int    `json:"version"`
		View    string `json:"view"`
		CanRead bool   `json:"can_read_drops"`
	}
	if !ok || err != nil || json.Unmarshal([]byte(info.Message), &data) != nil ||
		!data.CanRead || data.Version != 1 || data.View != "status" {
		t.Fatalf("expected scoped status response, got %T, %v", got, err)
	}
	users.user.Bot = true
	assertEmpty(ctx, path)
	users.user.Bot = false
	users.user.Deleted = true
	assertEmpty(ctx, path)
	users.user.Deleted = false
	freeze.frozen = true
	assertEmpty(ctx, path)
	freeze.frozen = false
	flyAdmin.owners = [2]int64{}
	assertEmpty(ctx, path)
}

func TestFlyAdminOverviewFixedRouteAndCounts(t *testing.T) {
	view, before, ok := flyAdminRequest("flygram.admin.v1/overview")
	if !ok || view != "overview" || before != 0 {
		t.Fatal("missing overview route")
	}
	for _, path := range []string{"flygram.admin.v1/overview/1", "flygram.admin.v1/overview/", "flygram.admin.v1/overview?owner=101"} {
		if _, _, ok := flyAdminRequest(path); ok {
			t.Fatalf("unexpected overview suffix accepted: %q", path)
		}
	}
	for _, tc := range []struct {
		value flyAdminOverview
		valid bool
	}{
		{flyAdminOverview{}, true},
		{flyAdminOverview{UsersTotal: flyAdminOverviewMax, PublishedDrops: flyAdminOverviewMax, ActiveDrops: flyAdminOverviewMax}, true},
		{flyAdminOverview{UsersTotal: flyAdminOverviewMax + 1}, false},
		{flyAdminOverview{PublishedDrops: flyAdminOverviewMax + 1}, false},
		{flyAdminOverview{UsersTotal: -1}, false},
		{flyAdminOverview{PublishedDrops: -1}, false},
		{flyAdminOverview{ActiveDrops: -1}, false},
		{flyAdminOverview{PublishedDrops: 2, ActiveDrops: 3}, false},
	} {
		if got := tc.value.valid(); got != tc.valid {
			t.Fatalf("valid(%+v) = %v want %v", tc.value, got, tc.valid)
		}
	}
}

func TestFlyAdminOverviewFailClosedBeforeQuery(t *testing.T) {
	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // Would panic if a denied request reached PostgreSQL.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	freeze := &flyAdminTestFreeze{}
	router := &Router{deps: Deps{Users: users, AccountFreeze: freeze, Limiter: flyAdminTestLimiter{}}}
	path := "flygram.admin.v1/overview"
	denied := func(ctx context.Context, path string) {
		t.Helper()
		got, err := router.onFlyGramNativeAdmin(ctx, path)
		if _, empty := got.(*tg.HelpDeepLinkInfoEmpty); !empty || err != nil {
			t.Fatalf("wanted empty denial, got %T, %v", got, err)
		}
	}
	denied(context.Background(), path)
	denied(WithUserID(context.Background(), 103), path)
	denied(WithUserID(context.Background(), 101), path+"/102")
	if users.calls != 0 {
		t.Fatal("unauthorized or malformed request reached account store")
	}
	ctx := WithUserID(context.Background(), 101)
	users.user.ID = 102
	denied(ctx, path)
	users.user.ID = 101
	users.user.Bot = true
	denied(ctx, path)
	users.user.Bot = false
	users.user.Deleted = true
	denied(ctx, path)
	users.user.Deleted = false
	freeze.frozen = true
	denied(ctx, path)
	freeze.frozen = false
	router.deps.Limiter = nil
	denied(ctx, path)
	router.deps.Limiter = flyAdminTestLimiter{}
	flyAdmin.owners = [2]int64{}
	denied(ctx, path)
}
