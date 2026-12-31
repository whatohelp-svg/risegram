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
)

const flyAdminPrefix = "flygram.admin.v1/"
const flyAdminPageSize = 20

var flyAdmin struct {
	owners [2]int64
	pool   *pgxpool.Pool
	team   bool
}

// Initialization runs once before the server starts serving. This dedicated
// allowlist is independent of bot, public web, and existing admin-service roles.
func InitFlyGramNativeAdmin(pool *pgxpool.Pool) {
	// A single verified ID within this realm. Never use Telegram IDs, names or the retired pair.
	flyAdmin.owners = parseFlyAdminOwners(os.Getenv("FLYGRAM_NATIVE_OWNER_ID"))
	flyAdmin.team = false
	if pool != nil && flyAdmin.owners[0] > 0 {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_, err := pool.Exec(ctx, flyTeamDDL)
		flyAdmin.team = err == nil
	}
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
	id, ok := flyAdminNumber(strings.TrimSpace(raw))
	if !ok {
		return [2]int64{}
	}
	return [2]int64{id, 0}
}

func flyAdminSlot(owners [2]int64, userID int64, authenticated bool) int {
	if authenticated && userID > 0 && userID == owners[0] {
		return 1
	}
	return 0
}

func flyRole(ctx context.Context, uid int64, authenticated bool) int {
	if !authenticated || uid <= 0 || flyAdmin.owners[0] <= 0 {
		return 0
	}
	if uid == flyAdmin.owners[0] {
		return 1
	}
	if !flyAdmin.team || flyAdmin.pool == nil {
		return 0
	}
	var ok bool
	if flyAdmin.pool.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM fly_admin_team WHERE owner_id=$1 AND member_id=$2)", flyAdmin.owners[0], uid).Scan(&ok) == nil && ok {
		return 2
	}
	return 0
}

func flyAdminRequest(path string) (view string, before int64, ok bool) {
	if path == flyAdminPrefix+"status" {
		return "status", 0, true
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
	GiftID      string `json:"gift_id"`
	Title       string `json:"title"`
	Price       int64  `json:"price_stars"`
	Supply      int64  `json:"supply_total"`
	Remaining   int64  `json:"remaining"`
	Enabled     bool   `json:"enabled"`
	PreviewGift string `json:"preview_gift_id,omitempty"`
}

type flyAdminDropList struct {
	Version    int            `json:"version"`
	View       string         `json:"view"`
	Items      []flyAdminDrop `json:"items"`
	NextBefore string         `json:"next_before,omitempty"`
}

// Native publication only. The bot's SQLite drafts and generic native gifts
// are different records. Never manufacture native previews for missing art.
const flyAdminDropQuery = `
SELECT c.gift_id, LEFT(r.title, 160), r.stars, r.availability_total,
       c.availability_remains, c.enabled,
       c.enabled AND NOT r.sold_out AND d.id IS NOT NULL
FROM star_gift_catalog c
JOIN star_gift_catalog_revisions r ON r.id = c.active_revision_id
LEFT JOIN documents d ON d.id = r.document_id
WHERE ($1::bigint = 0 OR c.gift_id < $1)
  AND EXISTS (
      SELECT 1 FROM star_gift_catalog_revisions origin
      WHERE origin.gift_id = c.gift_id
        AND origin.command_id ~ '^(rg-app-drop-[0-9]+-create|fly145-[0-9]+|flystudio-[0-9]+)$'
  )
ORDER BY c.gift_id DESC
LIMIT $2`

func onFlyAdminDrops(ctx context.Context, pool *pgxpool.Pool, before int64) (flyAdminDropList, error) {
	out := flyAdminDropList{Version: 1, View: "drops", Items: make([]flyAdminDrop, 0, flyAdminPageSize)}
	rows, err := pool.Query(ctx, flyAdminDropQuery, before, flyAdminPageSize+1)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	for rows.Next() {
		if len(out.Items) >= flyAdminPageSize {
			out.NextBefore = out.Items[len(out.Items)-1].GiftID
			break
		}
		var id int64
		var item flyAdminDrop
		var preview bool
		err = rows.Scan(&id, &item.Title, &item.Price, &item.Supply, &item.Remaining, &item.Enabled, &preview)
		if err != nil {
			return out, err
		}
		item.GiftID = strconv.FormatInt(id, 10)
		if preview {
			item.PreviewGift = item.GiftID
		}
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
	slot := flyRole(ctx, userID, authorized)
	if slot == 0 {
		return empty, nil
	}
	allowed, retry, err := r.deps.Limiter.AllowN(ctx, "flygram-native-admin:"+strconv.FormatInt(userID, 10), 1, 15, time.Minute)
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
		body, err = json.Marshal(flyReply{"version": 1, "view": "status", "can_read_drops": true, "can_preview_drops": true,
			"is_owner": slot == 1, "manage_team": slot == 1 && flyAdmin.team, "can_write_drops": flyWrites, "can_test_trades": flyTestTrader(userID)})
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
