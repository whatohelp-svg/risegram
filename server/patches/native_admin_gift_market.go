package rpc

import (
	"context"

	"github.com/jackc/pgx/v5/pgxpool"
)

const flyAdminGiftMarketPath = flyAdminPrefix + "gift-market"

type flyAdminGiftMarketView struct {
	Version           int   `json:"version"`
	View              string `json:"view"`
	ActiveListings    int64 `json:"active_listings"`
	SuspendedListings int64 `json:"suspended_listings"`
	OpenOffers        int64 `json:"open_offers"`
}

// Pinned gramsrv migrations 0095 and 0211. Keep this in one statement snapshot:
// listings and offers are coherently measured without reading actor IDs, rates,
// amounts, balances, private messages or unresolved support records.
const flyAdminGiftMarketQuery = `
SELECT l.active, l.suspended, (
	SELECT COUNT(*)
	FROM star_gift_offers
	WHERE status='pending' AND expires_at > FLOOR(EXTRACT(EPOCH FROM statement_timestamp()))::bigint
)
FROM (
	SELECT COUNT(*) FILTER (WHERE NOT suspended) AS active,
	       COUNT(*) FILTER (WHERE suspended) AS suspended
	FROM star_gift_listings
) l`

func onFlyAdminGiftMarket(ctx context.Context, pool *pgxpool.Pool) (flyAdminGiftMarketView, error) {
	out := flyAdminGiftMarketView{Version: 1, View: "gift_market"}
	err := pool.QueryRow(ctx, flyAdminGiftMarketQuery).Scan(&out.ActiveListings, &out.SuspendedListings, &out.OpenOffers)
	return out, err
}
