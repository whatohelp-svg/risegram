package rpc

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/domain"
)

// Counts are integers exactly representable in JSON clients using a double.
const flyAdminOverviewMax = int64(1<<53 - 1)

type flyAdminOverview struct {
	Version        int    `json:"version"`
	View           string `json:"view"`
	UsersTotal     int64  `json:"users_total"`
	PublishedDrops int64  `json:"published_drops"`
	ActiveDrops    int64  `json:"active_drops"`
}

func (o flyAdminOverview) valid() bool {
	return o.UsersTotal >= 0 && o.UsersTotal <= flyAdminOverviewMax &&
		o.PublishedDrops >= 0 && o.PublishedDrops <= flyAdminOverviewMax &&
		o.ActiveDrops >= 0 && o.ActiveDrops <= o.PublishedDrops
}

// Count living human native accounts (including frozen, excluding system
// accounts and tombstones), and the same native publications as the drops tab.
// Active means enabled, stock available, and art exists in the native catalog.
// This does not include unpublished bot drafts or return any account details.
const flyAdminOverviewQuery = `
WITH published AS (
    SELECT c.enabled,
           NOT r.sold_out AND (NOT r.limited OR c.availability_remains > 0) AS in_stock,
           EXISTS (SELECT 1 FROM documents d WHERE d.id = r.document_id) AS has_art
    FROM star_gift_catalog c
    JOIN star_gift_catalog_revisions r ON r.id = c.active_revision_id
    WHERE EXISTS (
        SELECT 1 FROM star_gift_catalog_revisions origin
        WHERE origin.gift_id = c.gift_id
          AND origin.command_id ~ '^rg-app-drop-[0-9]+-create$'
    )
)
SELECT
    (SELECT COUNT(*) FROM users
     WHERE deleted_at IS NULL AND NOT is_bot AND id <> ALL($1::bigint[])) AS users_total,
    COUNT(*) AS published_drops,
    COUNT(*) FILTER (WHERE enabled AND in_stock AND has_art) AS active_drops
FROM published
`

func readFlyAdminOverview(ctx context.Context, pool *pgxpool.Pool) (flyAdminOverview, error) {
	out := flyAdminOverview{Version: 1, View: "overview"}
	tx, err := pool.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		return flyAdminOverview{}, err
	}
	defer tx.Rollback(ctx)
	err = tx.QueryRow(ctx, flyAdminOverviewQuery, domain.SystemUserIDs()).Scan(
		&out.UsersTotal, &out.PublishedDrops, &out.ActiveDrops,
	)
	if err != nil {
		return flyAdminOverview{}, err
	}
	if !out.valid() {
		return flyAdminOverview{}, errors.New("invalid native admin aggregate")
	}
	if err := tx.Commit(ctx); err != nil {
		return flyAdminOverview{}, err
	}
	return out, nil
}
