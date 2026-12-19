package rpc

import (
	"context"
	"errors"
	"math"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

const flyAdminPreviewPrefix = flyAdminPrefix + "drop-preview/"

// Preview parameters are bounded and never execute a write.
type flyAdminPreviewDraft struct {
	GiftID, Supply, Price, StartsAt int64
	CanUpgrade                      bool
	ExpectedRevision                string
}

func parseFlyAdminDropPreview(path string) (flyAdminPreviewDraft, bool) {
	var result flyAdminPreviewDraft
	suffix, matched := strings.CutPrefix(path, flyAdminPreviewPrefix)
	if !matched || len(suffix) > 108 {
		return result, false
	}
	parts := strings.Split(suffix, "/")
	if len(parts) != 6 {
		return result, false
	}
	gift, giftOK := flyAdminNumber(parts[0])
	supply, supplyOK := flyAdminNumber(parts[1])
	price, priceOK := flyAdminNumber(parts[2])
	if !giftOK || !supplyOK || !priceOK || supply > math.MaxInt32 || price > math.MaxInt32 {
		return result, false
	}
	if parts[3] != "0" && parts[3] != "1" {
		return result, false
	}
	var starts int64
	if parts[4] != "0" {
		var ok bool
		starts, ok = flyAdminNumber(parts[4])
		if !ok || starts > 253402300799 { // Last instant in year 9999 UTC.
			return result, false
		}
	}
	if parts[5] != "0" {
		current, collectible, split := strings.Cut(parts[5], "-")
		_, currentOK := flyAdminNumber(current)
		_, collectibleOK := flyAdminNumber(collectible)
		if !split || !currentOK || (!collectibleOK && collectible != "0") {
			return result, false
		}
	}
	return flyAdminPreviewDraft{GiftID: gift, Supply: supply, Price: price,
		StartsAt: starts, CanUpgrade: parts[3] == "1", ExpectedRevision: parts[5]}, true
}

func (d flyAdminPreviewDraft) scheduleAllowed(now time.Time) bool {
	return d.StartsAt == 0 || d.StartsAt > now.Unix()
}

type flyAdminDropPreview struct {
	Version     int    `json:"version"`
	View        string `json:"view"`
	GiftID      string `json:"gift_id"`
	Title       string `json:"title"`
	Price       int64  `json:"price_stars"`
	Supply      int64  `json:"supply_total"`
	Upgrade     bool   `json:"allow_upgrade"`
	StartsAt    int64  `json:"starts_at"`
	Revision    string `json:"revision"`
	PreviewGift string `json:"preview_gift_id"`
}

// Restrict to art resolvable from the existing native public catalog.
const flyAdminPreviewQuery = `
SELECT LEFT(COALESCE(NULLIF(TRIM(r.title),''),'NFT #'||c.gift_id), 80), r.id, COALESCE(cr.id, 0),
       COALESCE(cr.upgrade_stars > 0 AND cr.supply_total > cr.issued, false)
FROM star_gift_catalog c
JOIN star_gift_catalog_revisions r ON r.id = c.active_revision_id
JOIN documents d ON d.id = r.document_id
LEFT JOIN star_gift_collectible_revisions cr
       ON cr.id = c.collectible_revision_id AND cr.status = 'published'
WHERE c.gift_id = $1 AND c.enabled AND NOT r.sold_out
`

var errFlyAdminPreviewUnavailable = errors.New("native drop preview unavailable")

func flyAdminPreviewResult(d flyAdminPreviewDraft, title string, catalogRev, collectibleRev int64, upgradeSupported bool) (flyAdminDropPreview, error) {
	revision := strconv.FormatInt(catalogRev, 10) + "-" + strconv.FormatInt(collectibleRev, 10)
	if catalogRev <= 0 || collectibleRev < 0 || (d.CanUpgrade && !upgradeSupported) ||
		(d.ExpectedRevision != "0" && d.ExpectedRevision != revision) {
		return flyAdminDropPreview{}, errFlyAdminPreviewUnavailable
	}
	giftID := strconv.FormatInt(d.GiftID, 10)
	return flyAdminDropPreview{Version: 1, View: "drop_preview", GiftID: giftID, Title: title,
		Price: d.Price, Supply: d.Supply, Upgrade: d.CanUpgrade, StartsAt: d.StartsAt,
		Revision: revision, PreviewGift: giftID}, nil
}

func readFlyAdminDropPreview(ctx context.Context, pool interface {
	QueryRow(context.Context, string, ...any) pgx.Row
}, draft flyAdminPreviewDraft) (flyAdminDropPreview, error) {
	var title string
	var catalogRev, collectibleRev int64
	var upgradeSupported bool
	err := pool.QueryRow(ctx, flyAdminPreviewQuery, draft.GiftID).Scan(&title, &catalogRev, &collectibleRev, &upgradeSupported)
	if errors.Is(err, pgx.ErrNoRows) {
		return flyAdminDropPreview{}, errFlyAdminPreviewUnavailable
	}
	if err != nil {
		return flyAdminDropPreview{}, err
	}
	return flyAdminPreviewResult(draft, title, catalogRev, collectibleRev, upgradeSupported)
}
