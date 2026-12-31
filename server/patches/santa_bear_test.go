package rpc

import (
	"bytes"
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/app/files"
	"telesrv/internal/store/postgres"
)

func TestSantaBearCatalog(t *testing.T) {
	ctx := context.Background()
	dsn := os.Getenv("TELESRV_TEST_POSTGRES_DSN")
	if dsn == "" {
		t.Skip("requires isolated database")
	}
	cfg, e := pgxpool.ParseConfig(dsn)
	if e != nil || !strings.HasSuffix(cfg.ConnConfig.Database, "_test") {
		t.Fatal("requires test database")
	}
	if e = postgres.Migrate(dsn); e != nil {
		t.Fatal(e)
	}
	pool, e := pgxpool.New(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer pool.Close()
	local, e := files.NewLocalFS(t.TempDir())
	if e != nil {
		t.Fatal(e)
	}
	art, e := os.ReadFile(os.Getenv("FLY_BEAR_TEST_ASSET"))
	if e != nil {
		t.Fatal(e)
	}
	key, e := local.Put(ctx, art)
	if e != nil || key != santaBearKey {
		t.Fatal(key, e)
	}
	if _, e = (santaBearAsset{local}).Put(ctx, []byte("wrong")); e == nil {
		t.Fatal("accepted wrong animation")
	}
	guard := files.NewGuardedBlobBackend(local, files.NewLocalDiskSpaceGuard(t.TempDir(), 1<<30))
	if santaBearRelease.Format(time.RFC3339) != "2026-12-31T14:00:00Z" {
		t.Fatal("unexpected release date")
	}
	if e = seedSantaBear(ctx, pool, guard, 2, time.Now().Add(time.Hour)); !errors.Is(e, errBearEarly) {
		t.Fatal("early release", e)
	}
	var nBefore int
	if e = pool.QueryRow(ctx, "SELECT count(*) FROM star_gift_catalog_revisions WHERE command_id=$1", santaBearCommand).Scan(&nBefore); e != nil || nBefore != 0 {
		t.Fatal("offer appeared before release", nBefore, e)
	}
	done := make(chan error, 2)
	for i := 0; i < 2; i++ {
		go func() { done <- seedSantaBear(ctx, pool, guard, 2, time.Now().Add(-time.Minute)) }()
	}
	for i := 0; i < 2; i++ {
		if e = <-done; e != nil {
			t.Fatal(e)
		}
	}
	var count int
	var id int64
	e = pool.QueryRow(ctx, `SELECT count(*),coalesce(max(c.gift_id),0) FROM star_gift_catalog c JOIN star_gift_catalog_revisions r ON r.id=c.active_revision_id JOIN documents d ON d.id=r.document_id JOIN file_blobs f ON f.location_key='doc:'||d.id WHERE r.command_id=$1 AND r.title='Santa Bear' AND r.stars=50 AND r.convert_stars=43 AND c.enabled AND NOT r.limited AND f.object_key=$2 AND d.size=$3`, santaBearCommand, key, len(art)).Scan(&count, &id)
	if e != nil || count != 1 {
		t.Fatal(count, e)
	}
	gift, ok, e := postgres.NewStarGiftStore(pool).CatalogGift(ctx, id)
	if e != nil || !ok || !gift.Sticker.IsSticker() {
		t.Fatal(ok, e)
	}
	download, n, e := guard.GetRange(ctx, key, 0, 0)
	if e != nil || n != int64(len(art)) || !bytes.Equal(download, art) {
		t.Fatal(n, e)
	}
}
