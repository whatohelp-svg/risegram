package postgres

import (
	"context"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"telesrv/internal/domain"
)

func TestFlyGramModelAnimationDualReadsFixture(t *testing.T) {
	dsn := os.Getenv("FLYGRAM_MODEL_FIXTURE_DSN")
	if dsn == "" {
		t.Skip("synthetic fixture only")
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil || cfg.ConnConfig.Host != "127.0.0.1" ||
		!strings.HasSuffix(cfg.ConnConfig.Database, "_test") {
		t.Fatal("a loopback _test database exclusively for the synthetic fixture is required")
	}
	cfg.ConnConfig.DefaultQueryExecMode = pgx.QueryExecModeExec
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer cancel()
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := NewStarGiftStore(pool)
	expectations := map[int64]string{
		1: `{"v": 1, "layers": [1, 2]}`,
		3: `{"v": 1.0, "layers": [1, 2]}`,
		4: `{"v": 2, "layers": [3]}`,
		5: `{"v": 3}`,
	}
	for id, want := range expectations {
		data, ok, err := store.CollectibleAnimationJSON(ctx, 8001, domain.StarGiftCollectibleModel, id)
		if !ok || err != nil || string(data) != want {
			t.Fatalf("fixture model %d: got %q, present=%t, err=%v", id, data, ok, err)
		}
	}
	data, ok, err := store.CollectibleAnimationJSON(ctx, 8001, domain.StarGiftCollectiblePattern, 111)
	if !ok || err != nil || string(data) != `{"fixture": "unchanged"}` {
		t.Fatalf("pattern read changed: %q %t %v", data, ok, err)
	}

	models, err := listAnimatedCollectibleAttributes(ctx, pool, 21, domain.StarGiftCollectibleModel,
		collectibleRevisionReadOptions{includeAnimationJSON: true})
	if err != nil || len(models) != len(expectations) {
		t.Fatalf("unexpected full list length %d: %v", len(models), err)
	}
	for _, model := range models {
		if string(model.Animation.JSON) != expectations[model.ID] || model.Document.ID != 100+model.ID {
			t.Fatalf("fixture model %d lost exact JSON or document association", model.ID)
		}
	}
	models, err = listAnimatedCollectibleAttributes(ctx, pool, 21, domain.StarGiftCollectibleModel,
		collectibleRevisionReadOptions{includeAnimationJSON: true, samplePerKind: 1})
	if err != nil || len(models) != 1 || string(models[0].Animation.JSON) != expectations[models[0].ID] {
		t.Fatalf("sampled JSON query mismatch: count %d, err %v", len(models), err)
	}
	models, err = listAnimatedCollectibleAttributes(ctx, pool, 21, domain.StarGiftCollectibleModel,
		collectibleRevisionReadOptions{})
	if err != nil || len(models) != len(expectations) {
		t.Fatalf("metadata-only catalog read changed: count %d, err %v", len(models), err)
	}
	for _, model := range models {
		if len(model.Animation.JSON) != 0 {
			t.Fatal("metadata-only read unexpectedly retrieved animation JSON")
		}
	}
	blob, ok, err := store.CollectibleAnimationBlob(ctx, 8001, domain.StarGiftCollectibleModel, 1)
	if !ok || err != nil || blob.LocationKey != "doc:101" || blob.ObjectKey != "fixture-doc:101" {
		t.Fatalf("original TGS location changed: present=%t, err=%v", ok, err)
	}
}
