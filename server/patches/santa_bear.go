package rpc

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"go.uber.org/zap"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/app/stargifts"
	"telesrv/internal/domain"
	"telesrv/internal/store/postgres"
)

const (
	santaBearKey     = "0e6bd8ae95c3c3325b4a324625979cfba086cb36441446b69396ad5c0e8d3aef"
	santaBearCommand = "fly15-seasonal-santa-bear-create"
)

// This gift is shipped in the immutable gift-blobs image. Only accept the
// exact file after a read through the same media backend used for downloads.
type santaBearAsset struct{ stargifts.BlobBackend }

func (a santaBearAsset) Put(ctx context.Context, data []byte) (string, error) {
	if fmt.Sprintf("%x", sha256.Sum256(data)) != santaBearKey {
		return "", fmt.Errorf("unexpected Santa Bear animation")
	}
	actual, err := a.Get(ctx, santaBearKey)
	if err != nil || !bytes.Equal(actual, data) {
		return "", fmt.Errorf("Santa Bear download verification failed")
	}
	return santaBearKey, nil
}

// 19:00 in Kazakhstan (UTC+05:00). A restart re-arms the same deadline.
var santaBearRelease = time.Date(2026, time.December, 31, 14, 0, 0, 0, time.UTC)
var errBearEarly = errors.New("Santa Bear is not yet available")

func RunSantaBear(ctx context.Context, pool *pgxpool.Pool, blobs stargifts.BlobBackend, dc int, catalog *stargifts.Service, log *zap.Logger) {
	if pool == nil || pool.Config().ConnConfig.Database != "flygram_fresh" {
		return
	}
	data, err := blobs.Get(ctx, santaBearKey)
	if err != nil || fmt.Sprintf("%x", sha256.Sum256(data)) != santaBearKey {
		log.Warn("Santa Bear missing from server image")
		return
	}
	log.Info("Santa Bear release armed", zap.Time("release_utc", santaBearRelease), zap.Int("asset_bytes", len(data)))
	delay := time.Until(santaBearRelease)
	for attempt := 0; attempt < 20; attempt++ {
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-timer.C:
		}
		err = seedSantaBear(ctx, pool, blobs, dc, santaBearRelease)
		if err == nil {
			catalog.InvalidateStarGiftCatalog()
			log.Info("Santa Bear release checked")
			return
		}
		if errors.Is(err, errBearEarly) {
			delay = 250 * time.Millisecond
			continue
		}
		log.Warn("Santa Bear import retry", zap.Error(err))
		delay = 10 * time.Second
	}
	log.Error("Santa Bear catalog release failed")
}

// Install once even with concurrent starts. Respect later catalog edits,
// including a disabled offer. Never touch a customer's gift or balance.
func seedSantaBear(parent context.Context, pool *pgxpool.Pool, blobs stargifts.BlobBackend, dc int, release time.Time) error {
	ctx, cancel := context.WithTimeout(parent, 6*time.Second)
	defer cancel()
	if pool == nil || blobs == nil || blobs.Name() != string(domain.MediaBackendLocalFS) {
		return fmt.Errorf("expected local gift storage")
	}
	tx, err := pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, "SELECT pg_advisory_xact_lock(hashtextextended($1,0))", santaBearCommand); err != nil {
		return err
	}
	var due bool
	if err = tx.QueryRow(ctx, "SELECT clock_timestamp() >= $1::timestamptz", release).Scan(&due); err != nil {
		return err
	}
	if !due {
		return errBearEarly
	}
	var present bool
	err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM star_gift_catalog_revisions WHERE command_id=$1 OR lower(title)='santa bear' OR animation_sha256=decode($2,'hex'))`, santaBearCommand, santaBearKey).Scan(&present)
	if err != nil || present {
		return err
	}
	raw, err := blobs.Get(ctx, santaBearKey)
	if err != nil {
		return err
	}
	service := stargifts.NewService(postgres.NewStarGiftStore(tx), santaBearAsset{blobs}, dc)
	art, err := service.PrepareAnimation("santa-bear.tgs", raw)
	if err != nil {
		return err
	}
	// Keep the original gzip container under 64 KiB. Validation and the JSON
	// preview still go through the normal gift importer.
	hash := sha256.Sum256(raw)
	art.TGS, art.SHA256 = raw, hash[:]
	_, err = service.CreateCatalogRevision(ctx, domain.StarGiftCatalogWrite{
		Title: "Santa Bear", Stars: 50, ConvertStars: 43, Enabled: true, SortOrder: 11,
		Animation: art, Actor: "flygram-catalog", CommandID: santaBearCommand,
	})
	if err != nil {
		return err
	}
	return tx.Commit(ctx)
}
