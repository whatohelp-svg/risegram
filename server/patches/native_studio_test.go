package rpc

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5/pgxpool"
	"os"
	"strings"
	"telesrv/internal/app/files"
	"telesrv/internal/app/stargifts"
	"telesrv/internal/domain"
	"telesrv/internal/store/postgres"
	"testing"
	"time"
)

func TestStudioScope(t *testing.T) {
	s := studioSpec{Nonce: "f24d9789-5038-4393-a1a7-95b6cb2b4632", Amount: 50}
	if s.valid("studio.stars", 0, true, false) || s.valid("studio.drop", 1, true, true) || s.valid("studio.stars", 1, false, true) || !s.valid("studio.stars", 0, false, true) {
		t.Fatal("scope")
	}
}
func TestStudioTransactions(t *testing.T) {
	dsn := os.Getenv("TELESRV_TEST_POSTGRES_DSN")
	if dsn == "" {
		t.Skip("requires test database")
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil || !strings.HasSuffix(cfg.ConnConfig.Database, "_test") {
		t.Fatal("requires dedicated test database")
	}
	if e := postgres.Migrate(dsn); e != nil {
		t.Fatal(e)
	}
	ctx := context.Background()
	pool, e := pgxpool.New(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer pool.Close()
	tx, e := pool.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	defer tx.Rollback(ctx)
	u, e := postgres.NewUserStore(tx).Create(ctx, domain.User{Phone: "+17810293847", AccessHash: 98211, FirstName: "Studio"})
	if e != nil {
		t.Fatal(e)
	}
	old, enabled, cat, blobs, dc := flyAdmin, winterEnabled, studioCatalog, studioBlobs, studioDC
	defer func() { flyAdmin, winterEnabled, studioCatalog, studioBlobs, studioDC = old, enabled, cat, blobs, dc }()
	fs, e := files.NewLocalFS(t.TempDir())
	if e != nil {
		t.Fatal(e)
	}
	studioBlobs, studioDC = fs, 2
	studioCatalog = stargifts.NewService(postgres.NewStarGiftStore(tx), fs, 2)
	winterEnabled = true
	owner, e := postgres.NewUserStore(tx).Create(ctx, domain.User{Phone: "+17810293848", AccessHash: 98212, FirstName: "Owner"})
	if e != nil {
		t.Fatal(e)
	}
	flyAdmin.owners[0] = owner.ID
	flyAdmin.team = true
	if _, e = tx.Exec(ctx, flyTeamDDL); e != nil {
		t.Fatal(e)
	}
	if _, e = tx.Exec(ctx, "INSERT INTO fly_admin_team(owner_id,member_id) VALUES($1,$2)", owner.ID, u.ID); e != nil {
		t.Fatal(e)
	}
	if _, e = tx.Exec(ctx, studioDDL); e != nil {
		t.Fatal(e)
	}
	c := flyCommand{Action: "studio.stars", Target: `{"nonce":"f24d9789-5038-4393-a1a7-95b6cb2b4632","amount":501}`}
	call := func() error { _, e := studioAction(ctx, tx, u.ID, c, time.Now()); return e }
	if call() == nil {
		t.Fatal("grant missing")
	}
	if _, e = tx.Exec(ctx, "INSERT INTO fly_studio_access(actor,drops,self_stars) VALUES($1,true,true)", u.ID); e != nil {
		t.Fatal(e)
	}
	for i := 0; i < 2; i++ {
		if e = call(); e != nil {
			t.Fatal(e)
		}
	}
	var balance int64
	if e = tx.QueryRow(ctx, "SELECT balance FROM stars_balances WHERE user_id=$1", u.ID).Scan(&balance); e != nil || balance != 501 {
		t.Fatal(balance, e)
	}
	for i, nft := range []bool{false, true} {
		c = flyCommand{Action: "studio.drop", Target: fmt.Sprintf(`{"nonce":"f24d9789-5038-4393-a1a7-95b6cb2b461%d","title":"Test","amount":35,"supply":10,"nft":%t}`, i, nft), Auth: []byte(`{"v":"5.7.4","w":512,"h":512,"fr":30,"ip":0,"op":60,"layers":[{"ty":4,"ip":0,"op":60,"shapes":[]}]}`)}
		if e = call(); e != nil {
			t.Fatal(nft, e)
		}
		if e = call(); e != nil {
			t.Fatal(e)
		}
	}
	var n int
	if e = tx.QueryRow(ctx, "SELECT count(*) FROM fly_studio_receipts WHERE actor=$1", u.ID).Scan(&n); e != nil || n != 3 {
		t.Fatal(n, e)
	}

	if _, e = tx.Exec(ctx, "DELETE FROM fly_admin_team WHERE owner_id=$1 AND member_id=$2", owner.ID, u.ID); e != nil {
		t.Fatal(e)
	}
	if call() == nil {
		t.Fatal("revoked admin retained studio")
	}
}
