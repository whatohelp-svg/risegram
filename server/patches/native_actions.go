package rpc

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/store/postgres"
)

var flyBrand = regexp.MustCompile(`(?i)https?://\S+|[@#]\w+|[\w.-]+\.[a-z]{2,}\S*|\b(?:risegram|riseiris|telegram)\b`)

func flyUpdateText(s string) string {
	return flyBrand.ReplaceAllStringFunc(s, func(w string) string {
		switch strings.ToLower(w) {
		case "risegram", "telegram":
			return "FlyGram"
		case "riseiris":
			return "FlyIris"
		}
		return w
	})
}

var flyWrites, flyTrades, flyPayments, winterEnabled bool

const flyDDL = `
CREATE TABLE IF NOT EXISTS fly_drafts(
 id bigserial PRIMARY KEY, actor bigint NOT NULL, spec text NOT NULL, title text NOT NULL,
 starts bigint NOT NULL, state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','scheduled','live','paused','failed')),
 version integer NOT NULL DEFAULT 1, gift bigint UNIQUE);
CREATE UNIQUE INDEX IF NOT EXISTS fly_draft_once ON fly_drafts(actor,spec) WHERE state='draft';
CREATE INDEX IF NOT EXISTS fly_due ON fly_drafts(starts) WHERE state='scheduled';
CREATE TABLE IF NOT EXISTS fly_drop_events(
 id bigserial PRIMARY KEY, draft bigint NOT NULL REFERENCES fly_drafts(id), actor bigint NOT NULL,
 state text NOT NULL, at timestamptz NOT NULL DEFAULT now());
`

// Never initialize on an ordinary production connection, even with a stray feature flag.
func InitFly145(ctx context.Context, p *pgxpool.Pool, payments bool) {
	if p == nil || flyAdmin.owners[0] == 0 {
		return
	}
	name := p.Config().ConnConfig.Database
	if name == "flygram_fresh" && os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1" {
		if _, err := p.Exec(ctx, postgres.WinterDDL); err != nil {
			panic("FlyGram winter schema unavailable")
		}
		winterEnabled = true
		flyPayments = payments
		return
	}
	if name != os.Getenv("FLYGRAM_ISOLATED_DB") || !(strings.HasSuffix(name, "_test") || strings.HasSuffix(name, "_staging")) {
		return
	}
	if os.Getenv("FLYGRAM_TRADE_TEST") == "1" {
		var installed bool
		if e := p.QueryRow(ctx, "SELECT to_regclass('flygram_trades') IS NOT NULL AND to_regclass('flygram_trade_revisions') IS NOT NULL").Scan(&installed); e == nil {
			partner, valid := flyAdminNumber(os.Getenv("FLYGRAM_TRADE_TEST_PARTNER_ID"))
			if installed && valid && partner != flyAdmin.owners[0] {
				flyAdmin.owners[1] = partner
				flyTrades = true
			}
		}
	}
	flyPayments = payments
	if os.Getenv("FLYGRAM_DROP_WRITES") != "1" {
		return
	}
	if _, e := p.Exec(ctx, flyDDL); e != nil {
		return
	}
	flyWrites = true
	go func() {
		tick := time.NewTicker(10 * time.Second)
		defer tick.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
				runDue(ctx, p)
			}
		}
	}()
}

type flyCommand struct {
	Action, Target string
	Version        int
	Auth           []byte
}
type flyReply = map[string]any

var flyDenied = errors.New("action unavailable")

func (r *Router) flyAction(ctx context.Context, raw string) (*tg.DataJSON, error) {
	if len(raw) > 710000 || flyAdmin.pool == nil {
		return nil, methodInvalidErr()
	}
	if len(raw) > 2048 && !strings.HasPrefix(raw, `{"action":"studio.drop",`) {
		return nil, methodInvalidErr()
	}
	var c flyCommand
	if json.Unmarshal([]byte(raw), &c) != nil || len(raw) > 2048 && c.Action != "studio.drop" {
		return nil, inputRequestInvalidErr()
	}
	defer clear(c.Auth)
	winter := winterEnabled && strings.HasPrefix(c.Action, "winter.")
	if !winter && !flyWrites && !flyTrades && !flyAdmin.team {
		return nil, methodInvalidErr()
	}
	uid, ok, err := r.currentUserID(ctx)
	if err != nil || !ok || uid <= 0 || (!winter && flyRole(ctx, uid, ok) == 0) || r.deps.Limiter == nil {
		return nil, methodInvalidErr()
	}
	key, ok := AuthKeyIDFrom(ctx)
	if !ok || key == ([8]byte{}) {
		return nil, authKeyUnregisteredErr()
	}
	allowed, retry, err := r.deps.Limiter.AllowN(ctx, fmt.Sprintf("fly145:%d", uid), 1, 30, time.Minute)
	if err != nil {
		return nil, internalErr()
	}
	if !allowed {
		return nil, floodWaitErr(retry)
	}
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	tx, e := flyAdmin.pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.Serializable})
	if e != nil {
		return nil, internalErr()
	}
	defer tx.Rollback(ctx)
	now, active := flyActiveAt(ctx, tx, uid)
	if !active || (!winter && !flyRoleLocked(ctx, tx, uid)) {
		return nil, methodInvalidErr()
	}
	var data flyReply
	if winter && strings.HasPrefix(c.Action, "winter.advent") {
		data, e = postgres.FlyAdvent(ctx, tx, uid, strings.TrimPrefix(c.Action, "winter."), c.Target, sessionIDOrZero(ctx), now, os.Getenv("FLYGRAM_ADVENT_RELEASED_AT"))
	} else if winter {
		var hash [32]byte
		if len(c.Auth) == 32 {
			hash = sha256.Sum256(c.Auth)
		}
		data, e = postgres.FlyWinter(ctx, tx, uid, strings.TrimPrefix(c.Action, "winter."), c.Target, c.Version, key, sessionIDOrZero(ctx), hash, flyPayments)
	} else {
		switch c.Action {
		case "studio.info", "studio.stars", "studio.drop":
			data, e = studioAction(ctx, tx, uid, c, now)
		case "summary", "team", "lookup", "grant", "revoke", "access_log":
			data, e = flyTeamAction(ctx, tx, uid, c)

		case "trade", "approve", "reject", "trades":
			if !flyTestTrader(uid) {
				return nil, methodInvalidErr()
			}
			var hash [32]byte
			if len(c.Auth) > 0 {
				hash = sha256.Sum256(c.Auth)
			}
			data, e = postgres.FlyTrade(ctx, tx, flyAdmin.owners, uid, c.Action, c.Target, c.Version, key, sessionIDOrZero(ctx), hash, flyPayments)
		default:
			if !flyWrites {
				return nil, methodInvalidErr()
			}
			data, e = dropAction(ctx, tx, uid, c)
		}
	}
	if e != nil {
		return nil, inputRequestInvalidErr()
	}
	b, e := json.Marshal(data)
	if e != nil || len(b) > 65536 || tx.Commit(ctx) != nil {
		return nil, internalErr()
	}
	if c.Action == "studio.drop" && studioCatalog != nil {
		studioCatalog.InvalidateStarGiftCatalog()
	}
	return &tg.DataJSON{Data: string(b)}, nil
}

func flyActive(ctx context.Context, tx pgx.Tx, uid int64) bool {
	_, ok := flyActiveAt(ctx, tx, uid)
	return ok
}

func flyActiveAt(ctx context.Context, tx pgx.Tx, uid int64) (time.Time, bool) {
	var now time.Time
	err := tx.QueryRow(ctx, `SELECT statement_timestamp() FROM users WHERE id=$1 AND deleted_at IS NULL AND NOT is_bot
 AND NOT EXISTS(SELECT 1 FROM account_restrictions WHERE user_id=$1 AND frozen) FOR UPDATE`, uid).Scan(&now)
	return now, err == nil
}
func verifiedDrop(ctx context.Context, tx pgx.Tx, spec string, due bool) (flyAdminPreviewDraft, flyAdminDropPreview, error) {
	d, ok := parseFlyAdminDropPreview(flyAdminPreviewPrefix + spec)
	if !ok || d.ExpectedRevision == "0" || (!due && !d.scheduleAllowed(time.Now())) {
		return d, flyAdminDropPreview{}, flyDenied
	}
	if _, e := tx.Exec(ctx, "SELECT gift_id FROM star_gift_catalog WHERE gift_id=$1 FOR SHARE", d.GiftID); e != nil {
		return d, flyAdminDropPreview{}, e
	}
	v, e := readFlyAdminDropPreview(ctx, tx, d)
	return d, v, e
}
func event(ctx context.Context, tx pgx.Tx, id, uid int64, state string) error {
	_, e := tx.Exec(ctx, "INSERT INTO fly_drop_events(draft,actor,state) VALUES($1,$2,$3)", id, uid, state)
	return e
}
func dropAction(ctx context.Context, tx pgx.Tx, uid int64, c flyCommand) (flyReply, error) {
	var id int64
	switch c.Action {
	case "catalog":
		return flyCatalog(ctx, tx, c.Target)
	case "drafts", "audit":
		return dropHistory(ctx, tx, uid, c)
	case "draft":
		d, v, e := verifiedDrop(ctx, tx, c.Target, false)
		if e != nil {
			return nil, e
		}
		e = tx.QueryRow(ctx, `INSERT INTO fly_drafts(actor,spec,title,starts) VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING RETURNING id`, uid, c.Target, v.Title, d.StartsAt).Scan(&id)
		if errors.Is(e, pgx.ErrNoRows) {
			return flyReply{"status": "Такой черновик уже сохранён."}, nil
		}
		if e != nil {
			return nil, e
		}
		return flyReply{"status": "Сохранено в разделе «Мои дропы».", "id": fmt.Sprint(id)}, event(ctx, tx, id, uid, "draft")
	case "pause", "publish":
	default:
		return nil, flyDenied
	}
	id, ok := flyAdminNumber(c.Target)
	if !ok {
		return nil, flyDenied
	}
	var spec, state string
	var gift int64
	e := tx.QueryRow(ctx, `SELECT spec,state,COALESCE(gift,0) FROM fly_drafts WHERE id=$1 AND actor=$2 AND version=$3 FOR UPDATE`, id, uid, c.Version).Scan(&spec, &state, &gift)
	if e != nil {
		return nil, e
	}
	if c.Action == "pause" && (state == "live" || state == "scheduled") {
		if state == "live" {
			tag, e := tx.Exec(ctx, `UPDATE star_gift_catalog c SET enabled=false,updated_at=now() FROM star_gift_catalog_revisions r
 WHERE c.gift_id=$1 AND r.id=c.active_revision_id AND r.command_id=$2 AND c.enabled`, gift, fmt.Sprintf("fly145-%d", id))
			if e != nil || tag.RowsAffected() != 1 {
				return nil, flyDenied
			}
		}
		state = "paused"
	} else if c.Action == "publish" && state == "draft" {
		d, _, e := verifiedDrop(ctx, tx, spec, false)
		if e != nil {
			return nil, e
		}
		state = "scheduled"
		if d.StartsAt == 0 {
			gift, e = postgres.FlyPublish(ctx, tx, id, uid, d.GiftID, d.Price, d.Supply, d.CanUpgrade)
			if e != nil {
				return nil, e
			}
			state = "live"
		}
	} else {
		return nil, flyDenied
	}
	return flyReply{"status": stateLabel(state)}, saveDrop(ctx, tx, id, uid, gift, state)
}
func saveDrop(ctx context.Context, tx pgx.Tx, id, uid, gift int64, state string) error {
	_, e := tx.Exec(ctx, `UPDATE fly_drafts SET gift=NULLIF($1::bigint,0),state=$2,version=version+1 WHERE id=$3`, gift, state, id)
	if e != nil {
		return e
	}
	return event(ctx, tx, id, uid, state)
}
func runDue(parent context.Context, p *pgxpool.Pool) {
	ctx, cancel := context.WithTimeout(parent, 8*time.Second)
	defer cancel()
	tx, e := p.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.Serializable})
	if e != nil {
		return
	}
	defer tx.Rollback(ctx)
	var id, uid, gift int64
	var spec string
	if tx.QueryRow(ctx, `SELECT id,actor,spec FROM fly_drafts WHERE state='scheduled' AND starts<=extract(epoch FROM now()) ORDER BY starts,id LIMIT 1 FOR UPDATE SKIP LOCKED`).Scan(&id, &uid, &spec) != nil {
		return
	}
	state := "failed"
	if flyActive(ctx, tx, uid) && flyRoleLocked(ctx, tx, uid) {
		d, _, err := verifiedDrop(ctx, tx, spec, true)
		if err == nil {
			sub, err := tx.Begin(ctx)
			if err != nil {
				return
			}
			gift, err = postgres.FlyPublish(ctx, sub, id, uid, d.GiftID, d.Price, d.Supply, d.CanUpgrade)
			if err == nil {
				if sub.Commit(ctx) != nil {
					return
				}
				state = "live"
			} else {
				gift = 0
				sub.Rollback(ctx)
			}
		} else if !errors.Is(err, errFlyAdminPreviewUnavailable) {
			return
		}
	}
	if saveDrop(ctx, tx, id, uid, gift, state) == nil {
		_ = tx.Commit(ctx)
	}
}
func stateLabel(s string) string {
	return map[string]string{"draft": "Черновик", "scheduled": "Запланировано", "live": "Опубликовано", "paused": "На паузе", "failed": "Не опубликовано"}[s]
}
func dropHistory(ctx context.Context, tx pgx.Tx, uid int64, c flyCommand) (flyReply, error) {
	var cursor int64
	var err error
	if c.Target != "" {
		cursor, err = strconv.ParseInt(c.Target, 10, 64)
		if err != nil || cursor <= 0 {
			return nil, flyDenied
		}
	}
	query := `SELECT id,id,title,spec,state,version,actor,0 FROM fly_drafts WHERE actor=$1 AND ($2::bigint=0 OR id<$2) ORDER BY id DESC LIMIT 16`
	if c.Action == "audit" {
		query = `SELECT e.id,d.id,d.title,d.spec,e.state,0,e.actor,extract(epoch FROM e.at)::bigint FROM fly_drop_events e JOIN fly_drafts d ON d.id=e.draft WHERE $1::bigint>0 AND ($2::bigint=0 OR e.id<$2) ORDER BY e.id DESC LIMIT 16`
	}
	rows, e := tx.Query(ctx, query, uid, cursor)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	items := []flyReply{}
	out := flyReply{}
	for rows.Next() {
		if len(items) == 15 {
			out["next"] = items[14]["cursor"]
			break
		}
		var pos, id, actor, at int64
		var title, spec, state string
		var version int
		if e := rows.Scan(&pos, &id, &title, &spec, &state, &version, &actor, &at); e != nil {
			return nil, e
		}
		d, ok := parseFlyAdminDropPreview(flyAdminPreviewPrefix + spec)
		if !ok {
			return nil, flyDenied
		}
		start := "сразу"
		if d.StartsAt > 0 {
			start = time.Unix(d.StartsAt, 0).UTC().Format("02.01.2006 15:04 UTC")
		}
		cmd := ""
		upgrade := "нет"
		if d.CanUpgrade {
			upgrade = "да"
		}
		details := fmt.Sprintf("NFT #%d\nТираж %d · %d ★ за штуку\nСтарт — %s\nУлучшение — %s", d.GiftID, d.Supply, d.Price, start, upgrade)
		if at > 0 {
			details += fmt.Sprintf("\nАвтор %d · %s", actor, time.Unix(at, 0).UTC().Format("02.01.2006 15:04 UTC"))
		} else if state == "draft" {
			cmd = "publish"
		} else if state == "live" || state == "scheduled" {
			cmd = "pause"
		}
		items = append(items, flyReply{"id": fmt.Sprint(id), "cursor": fmt.Sprint(pos), "version": version, "label": fmt.Sprintf("#%d · %s · %s", id, title, stateLabel(state)), "summary": details, "command": cmd})
	}
	out["items"] = items
	return out, rows.Err()
}

// Catalog selection includes available native art even when it has no prior app drop.
func flyCatalog(ctx context.Context, tx pgx.Tx, cursor string) (flyReply, error) {
	var before int64
	if cursor != "" {
		n, ok := flyAdminNumber(cursor)
		if !ok {
			return nil, flyDenied
		}
		before = n
	}
	rows, e := tx.Query(ctx, `SELECT c.gift_id,LEFT(COALESCE(NULLIF(TRIM(r.title),''),'NFT #'||c.gift_id),80),r.stars,r.availability_total,c.availability_remains
 FROM star_gift_catalog c JOIN star_gift_catalog_revisions r ON r.id=c.active_revision_id
 JOIN documents d ON d.id=r.document_id
 WHERE ($1::bigint=0 OR c.gift_id<$1) AND c.enabled AND NOT r.sold_out
 ORDER BY c.gift_id DESC LIMIT $2`, before, flyAdminPageSize+1)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	items := []flyAdminDrop{}
	out := flyReply{"view": "drops", "version": 1}
	for rows.Next() {
		if len(items) == flyAdminPageSize {
			out["next_before"] = items[len(items)-1].GiftID
			break
		}
		var item flyAdminDrop
		var id int64
		if err := rows.Scan(&id, &item.Title, &item.Price, &item.Supply, &item.Remaining); err != nil {
			return nil, err
		}
		item.GiftID = fmt.Sprint(id)
		item.PreviewGift = item.GiftID
		item.Enabled = true
		items = append(items, item)
	}
	out["items"] = items
	return out, rows.Err()
}

const flyTeamDDL = `
CREATE TABLE IF NOT EXISTS fly_admin_team(
 owner_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 member_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 PRIMARY KEY(owner_id,member_id),CHECK(owner_id<>member_id));
CREATE TABLE IF NOT EXISTS fly_admin_events(
 id bigserial PRIMARY KEY, owner_id bigint NOT NULL, member_id bigint NOT NULL,
 granted boolean NOT NULL, at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS fly_admin_events_owner ON fly_admin_events(owner_id,id DESC);
`

func flyRoleLocked(ctx context.Context, tx pgx.Tx, actor int64) bool {
	if actor <= 0 || flyAdmin.owners[0] <= 0 {
		return false
	}
	if actor == flyAdmin.owners[0] {
		return true
	}
	if !flyAdmin.team {
		return false
	}
	var id int64
	return tx.QueryRow(ctx, "SELECT member_id FROM fly_admin_team WHERE owner_id=$1 AND member_id=$2 FOR SHARE", flyAdmin.owners[0], actor).Scan(&id) == nil
}

func teamMember(id int64, username string) flyReply {
	title := "ID " + strconv.FormatInt(id, 10)
	if username != "" {
		title = "@" + username + " · " + title
	}
	return flyReply{"id": strconv.FormatInt(id, 10), "label": title}
}

var teamUsername = regexp.MustCompile(`^@?[A-Za-z0-9_]{1,64}$`)

func flyTeamAction(ctx context.Context, tx pgx.Tx, actor int64, c flyCommand) (flyReply, error) {
	if c.Action == "summary" {
		var people, channels, gifts int64
		err := tx.QueryRow(ctx, `SELECT (SELECT count(*) FROM users WHERE deleted_at IS NULL AND NOT is_bot AND NOT support AND id<>1250000019),(SELECT count(*) FROM channels),(SELECT count(*) FROM peer_star_gifts)`).Scan(&people, &channels, &gifts)
		return flyReply{"message": fmt.Sprintf("Игроков — %d\nКаналов — %d\nПодарков — %d", people, channels, gifts)}, err
	}
	if !flyAdmin.team || actor != flyAdmin.owners[0] {
		return nil, flyDenied
	}
	switch c.Action {
	case "lookup":
		if !teamUsername.MatchString(c.Target) {
			return nil, flyDenied
		}
		id, byID := flyAdminNumber(c.Target)
		var username string
		var target int64
		e := tx.QueryRow(ctx, `SELECT id,username FROM users WHERE deleted_at IS NULL AND NOT is_bot AND NOT support AND id<>$1 AND id<>1250000019 AND (CASE WHEN $2::boolean THEN id=$3 ELSE lower(username)=lower($4) END)`, actor, byID, id, strings.TrimPrefix(c.Target, "@")).Scan(&target, &username)
		if e != nil {
			return nil, e
		}
		return teamMember(target, username), nil
	case "team":
		rows, e := tx.Query(ctx, `SELECT u.id,u.username FROM fly_admin_team a JOIN users u ON u.id=a.member_id WHERE owner_id=$1 ORDER BY u.id`, actor)
		if e != nil {
			return nil, e
		}
		defer rows.Close()
		items := []flyReply{}
		for rows.Next() {
			var id int64
			var name string
			if e = rows.Scan(&id, &name); e != nil {
				return nil, e
			}
			items = append(items, teamMember(id, name))
		}
		return flyReply{"items": items}, rows.Err()
	case "grant", "revoke":
		id, ok := flyAdminNumber(c.Target)
		if !ok || id == actor || id == 1250000019 {
			return nil, flyDenied
		}
		grant := c.Action == "grant"
		if grant {
			if !flyActive(ctx, tx, id) {
				return nil, flyDenied
			}
			tag, e := tx.Exec(ctx, `INSERT INTO fly_admin_team(owner_id,member_id)
   SELECT $1,id FROM users WHERE id=$2 AND NOT support AND NOT is_bot AND deleted_at IS NULL AND
   (SELECT count(*) FROM fly_admin_team WHERE owner_id=$1)<32 ON CONFLICT DO NOTHING`, actor, id)
			if e != nil || tag.RowsAffected() != 1 {
				return nil, flyDenied
			}
		} else {
			tag, e := tx.Exec(ctx, `DELETE FROM fly_admin_team WHERE owner_id=$1 AND member_id=$2`, actor, id)
			if e != nil || tag.RowsAffected() != 1 {
				return nil, flyDenied
			}
		}
		_, e := tx.Exec(ctx, "INSERT INTO fly_admin_events(owner_id,member_id,granted) VALUES($1,$2,$3)", actor, id, grant)
		return flyReply{"ok": true}, e
	case "access_log":
		var log string
		e := tx.QueryRow(ctx, `SELECT coalesce(string_agg(to_char(at AT TIME ZONE 'UTC','DD.MM HH24:MI')||CASE WHEN granted THEN ' + ' ELSE ' − ' END||member_id::text,chr(10) ORDER BY id DESC),'Записей пока нет') FROM (SELECT * FROM fly_admin_events WHERE owner_id=$1 ORDER BY id DESC LIMIT 20) a`, actor).Scan(&log)
		return flyReply{"message": "Изменения доступа · UTC\n" + log}, e
	}
	return nil, flyDenied
}

// Pair membership is checked only after the caller has an independent admin grant.
func flyTestTrader(id int64) bool {
	return flyTrades && flyAdmin.owners[1] > 0 && (id == flyAdmin.owners[0] || id == flyAdmin.owners[1])
}
