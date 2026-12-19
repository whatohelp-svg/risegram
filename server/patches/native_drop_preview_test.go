package rpc

import (
	"context"
	"testing"
	"time"

	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/domain"
)

func TestFlyAdminDropPreviewValidation(t *testing.T) {
	for _, suffix := range []string{
		"", "10/1/1/0/0", "10/1/1/0/0/0/1", "10/1/2147483648/0/0/0",
		"10/2147483648/1/0/0/0", "10/0/1/0/0/0", "10/1/0/0/0/0", "10/1/-1/0/0/0",
		"10/1/1/true/0/0", "10/1/1/2/0/0", "10/1/1/0/-1/0", "10/1/1/0/253402300800/0",
		"10/1/1/0/0/1", "10/1/1/0/0/1-01", "10/1/1/0/0/0-2", "10/1/1/0/0/1-2-3",
		"10/1/1/0/0/1-2?foo=1",
	} {
		if _, ok := parseFlyAdminDropPreview(flyAdminPreviewPrefix + suffix); ok {
			t.Fatalf("accepted %q", suffix)
		}
	}
	selected, ok := parseFlyAdminDropPreview(flyAdminPreviewPrefix + "9000000000000001/5/2147483647/1/1000/2-3")
	if !ok || !selected.CanUpgrade || selected.Supply != 5 || selected.Price != 2147483647 ||
		!selected.scheduleAllowed(time.Unix(999, 0)) || selected.scheduleAllowed(time.Unix(1000, 0)) {
		t.Fatalf("scope/validation mismatch: %+v", selected)
	}
	out, err := flyAdminPreviewResult(selected, "Existing gift", 2, 3, true)
	if err != nil || out.PreviewGift != "9000000000000001" || out.Revision != "2-3" || out.View != "drop_preview" {
		t.Fatalf("preview mismatch: %+v, %v", out, err)
	}
	if _, err = flyAdminPreviewResult(selected, "", 2, 3, false); err != errFlyAdminPreviewUnavailable {
		t.Fatal("gave unsupported upgrade preview")
	}
	if _, err = flyAdminPreviewResult(selected, "", 2, 4, true); err != errFlyAdminPreviewUnavailable {
		t.Fatal("accepted stale catalogue revision")
	}
}

func TestFlyAdminDropPreviewDeniesBeforeDatabaseLookup(t *testing.T) {
	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // A query would panic: denial must precede selection.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	router := &Router{deps: Deps{Users: users, AccountFreeze: &flyAdminTestFreeze{}, Limiter: flyAdminTestLimiter{}}}
	path := flyAdminPreviewPrefix + "10/2/1/0/0/0"
	for _, ctx := range []context.Context{context.Background(), WithUserID(context.Background(), 99)} {
		got, err := router.onFlyGramNativeAdmin(ctx, path)
		if _, empty := got.(*tg.HelpDeepLinkInfoEmpty); !empty || err != nil {
			t.Fatalf("unexpected denied preview result %T: %v", got, err)
		}
	}
	if users.calls != 0 {
		t.Fatal("unauthorized preview reached user lookup")
	}
	if result, err := router.onFlyGramNativeAdmin(WithUserID(context.Background(), 101),
		flyAdminPreviewPrefix+"10/2/1/0/1/0"); result != nil || err == nil {
		t.Fatalf("past schedule reached DB or was accepted: %T, %v", result, err)
	}
}
