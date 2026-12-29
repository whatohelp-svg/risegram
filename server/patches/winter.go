package postgres

import (
	"context"
	"crypto/rand"
	_ "embed"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"math/big"
	"strconv"
	"strings"
)

// Recompute only derived fields at boot. Do not advance the global schema
// version past the one understood by the previous MTProto image.
//
//go:embed fly_rating.sql
var FlyRatingScale string

var WinterDDL = FlyRatingScale + AdventDDL + `CREATE TABLE IF NOT EXISTS flygram_trades(
            id uuid PRIMARY KEY, initiator bigint NOT NULL CHECK(initiator>0),
            recipient bigint NOT NULL CHECK(recipient>0 AND initiator<>recipient),
            revision integer NOT NULL DEFAULT 1 CHECK(revision>0),
            initiator_approved boolean NOT NULL DEFAULT false,
            recipient_approved boolean NOT NULL DEFAULT false,
            state text NOT NULL DEFAULT 'open' CHECK(state IN ('open','completed','cancelled')),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CHECK (state <> 'completed' OR (initiator_approved AND recipient_approved))
        );
CREATE TABLE IF NOT EXISTS flygram_trade_revisions(
            trade_id uuid NOT NULL REFERENCES flygram_trades(id),
            revision integer NOT NULL CHECK(revision>0), editor bigint NOT NULL CHECK(editor>0),
            offered jsonb NOT NULL, requested jsonb NOT NULL, gram_units bigint NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(trade_id,revision)
        );
CREATE INDEX IF NOT EXISTS flygram_trades_initiator_history
            ON flygram_trades(initiator, updated_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS flygram_trades_recipient_history
            ON flygram_trades(recipient, updated_at DESC, id DESC);
CREATE TABLE IF NOT EXISTS fly_santa(
 id bigserial primary key,room bigint not null,host bigint not null,budget integer not null,
 state text not null default 'open', ends timestamptz not null default now()+interval '7 days');
CREATE UNIQUE INDEX IF NOT EXISTS fly_one_santa ON fly_santa(room) WHERE state IN ('open','drawn');
CREATE TABLE IF NOT EXISTS fly_entries(
 event bigint references fly_santa(id),member bigint,recipient bigint,
 primary key(event,member),unique(event,recipient),check(member<>recipient));
`

type winterInput struct {
	Peer, Give, Take, Room, Event, Cursor string
	Budget                                int
	Amount                                int64
}

func winterID(s string) int64 {
	v, e := strconv.ParseInt(s, 10, 64)
	if e != nil || v <= 0 {
		return 0
	}
	return v
}
func winterNum(v int64) string { return strconv.FormatInt(v, 10) }

func FlyWinter(ctx context.Context, tx pgx.Tx, uid int64, op, target string, version int, key [8]byte, session int64, proof [32]byte, payments bool) (flyRow, error) {
	if uid <= 0 {
		return nil, errFlyInvalid
	}
	var in winterInput
	switch op {
	case "list":
		data, e := flyTradeList(ctx, tx, uid, target)
		if e == nil {
			data["payments"] = payments
		}
		return data, e
	case "trade", "reject", "approve":
		var pair [2]int64
		e := tx.QueryRow(ctx, "SELECT initiator,recipient FROM flygram_trades WHERE id=$1::uuid AND (initiator=$2 OR recipient=$2)", target, uid).Scan(&pair[0], &pair[1])
		if e != nil {
			return nil, e
		}
		return FlyTrade(ctx, tx, pair, uid, op, target, version, key, session, proof, payments)
	case "groups":
		rows, e := tx.Query(ctx, `SELECT c.id,c.title,coalesce(s.state,'') FROM channel_members m JOIN channels c ON c.id=m.channel_id
 LEFT JOIN fly_santa s ON s.room=c.id AND s.state IN ('drawn','open') AND s.ends>now()
 WHERE m.user_id=$1 AND m.status='active' AND c.megagroup AND NOT c.deleted AND c.id>$2 ORDER BY c.id LIMIT 51`, uid, winterID(target))
		if e != nil {
			return nil, e
		}
		defer rows.Close()
		items := []flyRow{}
		out := flyRow{}
		for rows.Next() {
			var id int64
			var title, state string
			if e = rows.Scan(&id, &title, &state); e != nil {
				return nil, e
			}
			if len(items) == 50 {
				out["next"] = items[49]["id"]
				break
			}
			items = append(items, flyRow{"id": winterNum(id), "label": title, "state": state})
		}
		out["items"] = items
		return out, rows.Err()
	}
	if json.Unmarshal([]byte(target), &in) != nil {
		return nil, errFlyInvalid
	}
	switch op {
	case "event", "start", "join", "leave", "draw", "close":
		return winterSanta(ctx, tx, uid, op, in)
	case "inventory", "offer":
	default:
		return nil, errFlyInvalid
	}
	other := winterID(in.Peer)
	if other == uid || other == 0 {
		return nil, errFlyInvalid
	}
	var name string
	if err := tx.QueryRow(ctx, `SELECT coalesce(nullif(username,''),first_name) FROM users WHERE id=$1 AND deleted_at IS NULL AND NOT is_bot AND NOT support`, other).Scan(&name); err != nil {
		return nil, err
	}
	for _, p := range [][2]int64{{uid, other}, {other, uid}} {
		blocked, e := NewContactStore(tx).IsBlocked(ctx, p[0], p[1])
		if e != nil || blocked {
			return nil, errFlyInvalid
		}
	}
	if op == "inventory" {
		owner := uid
		if in.Take == "peer" {
			owner = other
		}
		rows, e := tx.Query(ctx, winterGifts+" AND g.id>$3 ORDER BY g.id LIMIT 41", owner, uid, winterID(in.Cursor))
		if e != nil {
			return nil, e
		}
		defer rows.Close()
		out := flyRow{"name": name, "payments": payments}
		items := []flyRow{}
		for rows.Next() {
			var id, msg, fee int64
			var label string
			if e = rows.Scan(&id, &msg, &fee, &label); e != nil {
				return nil, e
			}
			if len(items) == 40 {
				out["next"] = items[39]["id"]
				break
			}
			items = append(items, flyRow{"id": winterNum(id), "label": label, "fee": fee})
		}
		out["items"] = items
		return out, rows.Err()
	}
	if (!payments && in.Amount != 0) || in.Amount < -1000000000000000000 || in.Amount > 1000000000000000000 {
		return nil, errFlyInvalid
	}
	var count int
	if err := tx.QueryRow(ctx, "SELECT count(*) FROM flygram_trades WHERE initiator=$1 AND state='open' AND (recipient=$2 OR updated_at>now()-interval '1 day')", uid, other).Scan(&count); err != nil || count >= 20 {
		return nil, errFlyInvalid
	}
	refs := [2][][]int64{{}, {}}
	for i, raw := range []string{in.Give, in.Take} {
		if raw == "" {
			continue
		}
		var id, msg, fee int64
		var label string
		if e := tx.QueryRow(ctx, winterGifts+" AND g.id=$3", []int64{uid, other}[i], uid, winterID(raw)).Scan(&id, &msg, &fee, &label); e != nil {
			return nil, e
		}
		refs[i] = append(refs[i], []int64{id, msg, fee})
	}
	var id string
	if e := tx.QueryRow(ctx, `INSERT INTO flygram_trades(id,initiator,recipient) VALUES(gen_random_uuid(),$1,$2) RETURNING id::text`, uid, other).Scan(&id); e != nil {
		return nil, e
	}
	if _, e := tx.Exec(ctx, `INSERT INTO flygram_trade_revisions(trade_id,revision,editor,offered,requested,gram_units) VALUES($1::uuid,1,$2,$3::jsonb,$4::jsonb,$5)`, id, uid, refs[0], refs[1], in.Amount); e != nil {
		return nil, e
	}
	data, e := FlyTrade(ctx, tx, [2]int64{uid, other}, uid, "trade", id, 1, key, session, proof, payments)
	if e == nil {
		data["id"] = id
	}
	return data, e
}

const winterGifts = `SELECT g.id,p.msg_id,p.transfer_stars,concat(g.title,' #',g.num) FROM peer_star_gifts p JOIN unique_star_gifts g ON g.id=p.unique_gift_id
 WHERE p.owner_peer_type='user' AND p.owner_peer_id=$1 AND ($1=$2::bigint OR NOT p.unsaved)
 AND g.owner_peer_type='user' AND g.owner_peer_id=$1 AND NOT g.burned AND coalesce(g.owner_address,'')=''
 AND p.lifecycle_status='active' AND p.msg_id>0 AND p.can_transfer_at<=extract(epoch from now()) AND p.transfer_stars>=0
 AND NOT EXISTS(SELECT 1 FROM star_gift_listings WHERE unique_gift_id=g.id)
 AND NOT EXISTS(SELECT 1 FROM star_gift_offers WHERE unique_gift_id=g.id AND status='pending')`

func winterSanta(ctx context.Context, tx pgx.Tx, uid int64, op string, in winterInput) (flyRow, error) {
	room := winterID(in.Room)
	var title string
	var admin bool
	if e := tx.QueryRow(ctx, `SELECT c.title,m.role IN ('creator','admin') FROM channels c JOIN channel_members m ON m.channel_id=c.id
 WHERE c.id=$1 AND c.megagroup AND NOT c.deleted AND m.user_id=$2 AND m.status='active' FOR SHARE OF m`, room, uid).Scan(&title, &admin); e != nil {
		return nil, e
	}
	if op == "start" {
		if !admin || in.Budget < 1 || in.Budget > 1000000 {
			return nil, errFlyInvalid
		}
		if _, e := tx.Exec(ctx, "UPDATE fly_santa SET state='closed' WHERE room=$1 AND state IN ('open','drawn') AND ends<=now()", room); e != nil {
			return nil, e
		}
		if _, e := tx.Exec(ctx, "INSERT INTO fly_santa(room,host,budget) VALUES($1,$2,$3)", room, uid, in.Budget); e != nil {
			return nil, e
		}
	}
	out := flyRow{"title": title, "admin": admin}
	var id, end int64
	var budget int
	var state string
	err := tx.QueryRow(ctx, `SELECT id,budget,state,extract(epoch from ends)::bigint FROM fly_santa WHERE room=$1 AND state IN ('open','drawn') AND ends>now() FOR UPDATE`, room).Scan(&id, &budget, &state, &end)
	if err == pgx.ErrNoRows && op == "event" {
		return out, nil
	}
	if err != nil {
		return nil, err
	}
	if op != "start" && op != "event" && id != winterID(in.Event) {
		return nil, errFlyInvalid
	}
	if op == "close" && admin {
		_, e := tx.Exec(ctx, "UPDATE fly_santa SET state='closed' WHERE id=$1", id)
		return out, e
	}
	if state != "open" && op != "event" {
		return nil, errFlyInvalid
	}
	switch op {
	case "join":
		_, err = tx.Exec(ctx, "INSERT INTO fly_entries(event,member) VALUES($1,$2) ON CONFLICT DO NOTHING", id, uid)
	case "leave":
		_, err = tx.Exec(ctx, "DELETE FROM fly_entries WHERE event=$1 AND member=$2", id, uid)
	case "draw":
		if !admin {
			return nil, errFlyInvalid
		}
		rows, e := tx.Query(ctx, `SELECT f.member FROM fly_entries f JOIN channel_members m ON m.channel_id=$2 AND m.user_id=f.member AND m.status='active'
  JOIN users u ON u.id=f.member AND NOT u.is_bot AND u.deleted_at IS NULL
  WHERE f.event=$1 AND NOT EXISTS(SELECT 1 FROM account_restrictions WHERE user_id=f.member AND frozen) ORDER BY f.member LIMIT 501`, id, room)
		if e != nil {
			return nil, e
		}
		members, e := pgx.CollectRows(rows, pgx.RowTo[int64])
		if e != nil || len(members) < 3 || len(members) > 500 {
			return nil, errFlyInvalid
		}
		for i := len(members) - 1; i > 0; i-- {
			n, e := rand.Int(rand.Reader, big.NewInt(int64(i+1)))
			if e != nil {
				return nil, e
			}
			j := int(n.Int64())
			members[i], members[j] = members[j], members[i]
		}
		if _, e = tx.Exec(ctx, `UPDATE fly_entries f SET recipient=p.ids[(i%cardinality(p.ids))+1] FROM (SELECT $2::bigint[] ids) p CROSS JOIN LATERAL generate_subscripts(p.ids,1) i WHERE f.event=$1 AND f.member=p.ids[i]`, id, members); e != nil {
			return nil, e
		}
		if _, e = tx.Exec(ctx, "DELETE FROM fly_entries WHERE event=$1 AND recipient IS NULL", id); e != nil {
			return nil, e
		}
		_, err = tx.Exec(ctx, "UPDATE fly_santa SET state='drawn' WHERE id=$1", id)
		state = "drawn"
	case "event", "start":
	default:
		return nil, errFlyInvalid
	}
	if err != nil {
		return nil, err
	}
	var count int
	var joined bool
	var recipient int64
	if err = tx.QueryRow(ctx, `SELECT count(*),coalesce(bool_or(member=$2),false),coalesce(max(recipient) FILTER(WHERE member=$2),0) FROM fly_entries WHERE event=$1`, id, uid).Scan(&count, &joined, &recipient); err != nil {
		return nil, err
	}
	if count > 500 {
		return nil, errFlyInvalid
	}
	out["id"] = winterNum(id)
	out["budget"] = budget
	out["count"] = count
	out["joined"] = joined
	out["state"] = state
	out["ends"] = end
	if recipient > 0 {
		var label, username string
		if err = tx.QueryRow(ctx, `SELECT concat(first_name,' ',last_name,case when username<>'' then ' @'||username else '' end), coalesce(username,'') FROM users WHERE id=$1`, recipient).Scan(&label, &username); err != nil {
			return nil, err
		}
		out["username"] = username
		out["recipient"] = winterNum(recipient)
		out["label"] = strings.TrimSpace(label) + fmt.Sprintf(" · ID %d", recipient)
	}
	return out, nil
}
