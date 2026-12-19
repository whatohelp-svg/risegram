package rpc

import (
	"context"
	"encoding/json"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5/pgxpool"
	"go.uber.org/zap"
	"telesrv/internal/domain"
)

const flyAdminPrefix = "flygram.admin.v1/"
const flyAdminPageSize = 20

const (
	flyAdminPreviewMaxFileRef = 512
	flyAdminPreviewMaxDCID    = 65535
	flyAdminPreviewMIME       = "application/x-tgsticker"
)

var flyAdmin struct {
	owners [2]int64
	pool   *pgxpool.Pool
}

// Initialization runs once before the server starts serving. This dedicated
// allowlist is independent of bot, public web, and existing admin-service roles.
func InitFlyGramNativeAdmin(pool *pgxpool.Pool) {
	flyAdmin.owners = parseFlyAdminOwners(os.Getenv("FLYGRAM_NATIVE_ADMIN_USER_IDS"))
	flyAdmin.pool = pool
}

func flyAdminNumber(raw string) (int64, bool) {
	if len(raw) == 0 || len(raw) > 19 || raw[0] == '0' {
		return 0, false
	}
	for _, c := range raw {
		if c < '0' || c > '9' {
			return 0, false
		}
	}
	n, err := strconv.ParseInt(raw, 10, 64)
	return n, err == nil && n > 0
}

func parseFlyAdminOwners(raw string) [2]int64 {
	parts := strings.Split(raw, ",")
	if len(parts) != 2 {
		return [2]int64{}
	}
	first, ok1 := flyAdminNumber(strings.TrimSpace(parts[0]))
	second, ok2 := flyAdminNumber(strings.TrimSpace(parts[1]))
	if !ok1 || !ok2 || first == second {
		return [2]int64{}
	}
	return [2]int64{first, second}
}

func flyAdminSlot(owners [2]int64, userID int64, authenticated bool) int {
	if !authenticated || userID <= 0 || owners[0] <= 0 || owners[1] <= 0 || owners[0] == owners[1] {
		return 0
	}
	for i, owner := range owners {
		if owner == userID {
			return i + 1
		}
	}
	return 0
}

func flyAdminRequest(path string) (view string, before int64, ok bool) {
	if path == flyAdminPrefix+"status" {
		return "status", 0, true
	}
	if path == flyAdminPrefix+"overview" {
		return "overview", 0, true
	}
	drops := flyAdminPrefix + "drops"
	if path == drops {
		return "drops", 0, true
	}
	if cursor, found := strings.CutPrefix(path, drops+"/"); found {
		if value, valid := flyAdminNumber(cursor); valid {
			return "drops", value, true
		}
	}
	return "", 0, false
}

type flyAdminDrop struct {
	GiftID          string                   `json:"gift_id"`
	Title           string                   `json:"title"`
	Price           int64                    `json:"price_stars"`
	Supply          int64                    `json:"supply_total"`
	Remaining       int64                    `json:"remaining"`
	Enabled         bool                     `json:"enabled"`
	PreviewGift     string                   `json:"preview_gift_id,omitempty"`
	PreviewDocument *flyAdminPreviewDocument `json:"preview_document,omitempty"`
}

// []byte marshals as standard padded Base64. Keep the document ID/access
// hash as decimal strings so an Android JSON number cannot truncate them.
type flyAdminPreviewDocument struct {
	ID            string `json:"id"`
	AccessHash    string `json:"access_hash"`
	FileReference []byte `json:"file_reference"`
	DCID          int64  `json:"dc_id"`
	Size          int64  `json:"size"`
	MimeType      string `json:"mime_type"`
}

func flyAdminDropDocument(id, accessHash, dcID, size int64, ref []byte, mime string) *flyAdminPreviewDocument {
	if id <= 0 || accessHash == 0 || len(ref) == 0 || len(ref) > flyAdminPreviewMaxFileRef ||
		dcID < 1 || dcID > flyAdminPreviewMaxDCID || size < 1 || size > domain.MaxStarGiftTGSBytes ||
		mime != flyAdminPreviewMIME {
		return nil
	}
	return &flyAdminPreviewDocument{
		ID: strconv.FormatInt(id, 10), AccessHash: strconv.FormatInt(accessHash, 10),
		FileReference: ref, DCID: dcID, Size: size, MimeType: mime,
	}
}

type flyAdminDropList struct {
	Version    int            `json:"version"`
	View       string         `json:"view"`
	Items      []flyAdminDrop `json:"items"`
	NextBefore string         `json:"next_before,omitempty"`
}

// Native publication only. The bot's SQLite drafts and generic native gifts
// are different records. Only this owner-gated list returns animation refs
// for paused/sold-out drops. Match the exact active revision's document body
// index. An indexed record does not guarantee that storage has the bytes.
const flyAdminDropQuery = `
SELECT c.gift_id, LEFT(r.title, 160), r.stars, r.availability_total,
       c.availability_remains, c.enabled,
       c.enabled AND NOT r.sold_out AND d.id IS NOT NULL,
       COALESCE(art.id, 0), COALESCE(art.access_hash, 0), art.file_reference,
       COALESCE(art.dc_id, 0), COALESCE(art.size, 0), COALESCE(art.mime_type, '')
FROM star_gift_catalog c
JOIN star_gift_catalog_revisions r ON r.id = c.active_revision_id
LEFT JOIN documents d ON d.id = r.document_id
LEFT JOIN LATERAL (
    SELECT d.id, d.access_hash, d.file_reference, d.dc_id, d.size, d.mime_type
    FROM file_blobs b
    WHERE r.gift_id = c.gift_id
      AND d.id > 0 AND d.access_hash <> 0 AND d.dc_id BETWEEN 1 AND $4
      AND d.size BETWEEN 1 AND $5 AND octet_length(d.file_reference) BETWEEN 1 AND $3
      AND d.mime_type = $6
      AND b.location_key = 'doc:' || d.id::text
      AND b.object_key <> '' AND b.backend <> ''
      AND b.size = d.size AND b.mime_type = d.mime_type
      AND octet_length(b.sha256) = 32 AND b.sha256 = r.animation_sha256
) art ON true
WHERE ($1::bigint = 0 OR c.gift_id < $1)
  AND EXISTS (
      SELECT 1 FROM star_gift_catalog_revisions origin
      WHERE origin.gift_id = c.gift_id
        AND origin.command_id ~ '^rg-app-drop-[0-9]+-create$'
  )
ORDER BY c.gift_id DESC
LIMIT $2`

func onFlyAdminDrops(ctx context.Context, pool *pgxpool.Pool, before int64) (flyAdminDropList, error) {
	out := flyAdminDropList{Version: 1, View: "drops", Items: make([]flyAdminDrop, 0, flyAdminPageSize)}
	rows, err := pool.Query(ctx, flyAdminDropQuery, before, flyAdminPageSize+1,
		flyAdminPreviewMaxFileRef, flyAdminPreviewMaxDCID, domain.MaxStarGiftTGSBytes, flyAdminPreviewMIME)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	for rows.Next() {
		if len(out.Items) >= flyAdminPageSize {
			out.NextBefore = out.Items[len(out.Items)-1].GiftID
			break
		}
		var id, docID, accessHash, dcID, size int64
		var item flyAdminDrop
		var preview bool
		var ref []byte
		var mime string
		err = rows.Scan(&id, &item.Title, &item.Price, &item.Supply, &item.Remaining, &item.Enabled, &preview,
			&docID, &accessHash, &ref, &dcID, &size, &mime)
		if err != nil {
			return out, err
		}
		item.GiftID = strconv.FormatInt(id, 10)
		if preview {
			item.PreviewGift = item.GiftID
		}
		item.PreviewDocument = flyAdminDropDocument(docID, accessHash, dcID, size, ref, mime)
		out.Items = append(out.Items, item)
	}
	return out, rows.Err()
}

func (r *Router) onFlyGramNativeAdmin(ctx context.Context, path string) (any, error) {
	empty := &tg.HelpDeepLinkInfoEmpty{}
	view, before, ok := flyAdminRequest(path)
	draft, isPreview := parseFlyAdminDropPreview(path)
	if isPreview {
		view, ok = "drop_preview", true
	}
	if !ok || flyAdmin.owners[0] == 0 || flyAdmin.pool == nil || r.deps.Users == nil ||
		r.deps.AccountFreeze == nil || r.deps.Limiter == nil {
		return empty, nil
	}
	ctx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	userID, authorized, err := r.currentUserID(ctx)
	if err != nil {
		return nil, internalErr()
	}
	slot := flyAdminSlot(flyAdmin.owners, userID, authorized)
	if slot == 0 {
		return empty, nil
	}
	allowed, retry, err := r.deps.Limiter.AllowN(ctx, "flygram-native-admin:"+strconv.Itoa(slot), 1, 15, time.Minute)
	if err != nil {
		return nil, internalErr()
	}
	if !allowed {
		return nil, floodWaitErr(retry)
	}
	user, found, err := r.deps.Users.ByID(ctx, userID, userID)
	if err != nil {
		return nil, internalErr()
	}
	if !found || user.ID != userID || user.Bot || user.Deleted {
		return empty, nil
	}
	freeze, found, err := r.deps.AccountFreeze.AccountFreeze(ctx, userID)
	if err != nil {
		return nil, internalErr()
	}
	if found && freeze.Frozen {
		return empty, nil
	}

	var body []byte
	if view == "status" {
		body = []byte(`{"version":1,"view":"status","can_read_drops":true,"can_preview_drops":true,"can_read_overview":true}`)
	} else if view == "overview" {
		out, err := readFlyAdminOverview(ctx, flyAdmin.pool)
		if err != nil {
			return nil, internalErr()
		}
		body, err = json.Marshal(out)
		if err != nil {
			return nil, internalErr()
		}
	} else if isPreview {
		if !draft.scheduleAllowed(time.Now()) {
			return nil, inputRequestInvalidErr()
		}
		out, err := readFlyAdminDropPreview(ctx, flyAdmin.pool, draft)
		if err == errFlyAdminPreviewUnavailable {
			return nil, inputRequestInvalidErr()
		}
		if err != nil {
			return nil, internalErr()
		}
		body, err = json.Marshal(out)
		if err != nil {
			return nil, internalErr()
		}
	} else {
		out, err := onFlyAdminDrops(ctx, flyAdmin.pool, before)
		if err != nil {
			// Keep raw SQL errors and data out of RPC responses and access logs.
			return nil, internalErr()
		}
		body, err = json.Marshal(out)
		if err != nil {
			return nil, internalErr()
		}
	}
	if r.log != nil {
		r.log.Info("FlyGram native admin read", zap.Int("allowlist_slot", slot), zap.String("view", view))
	}
	return &tg.HelpDeepLinkInfo{Message: string(body)}, nil
}
