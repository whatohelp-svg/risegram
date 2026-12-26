package postgres

import (
	"bytes"
	"compress/gzip"
	"context"
	"crypto/rand"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"telesrv/internal/domain"
)

var errFlyInvalid = errors.New("invalid FlyGram operation")

// Allocate fresh document metadata, pointing to the same immutable object.
func flyCopyArt(ctx context.Context, tx pgx.Tx, doc *domain.Document) (domain.FileBlob, error) {
	b, found, err := NewMediaStore(tx).GetFileBlob(ctx, fmt.Sprintf("doc:%d", doc.ID))
	if err != nil || !found {
		return b, errFlyInvalid
	}
	var v [32]byte
	if _, err = rand.Read(v[:]); err != nil {
		return b, err
	}
	doc.ID = int64(binary.BigEndian.Uint64(v[:8]) & math.MaxInt64)
	doc.AccessHash = int64(binary.BigEndian.Uint64(v[8:16]) & math.MaxInt64)
	doc.FileReference = v[16:]
	var exists bool
	if err = tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM documents WHERE id=$1)", doc.ID).Scan(&exists); err != nil || exists || doc.ID == 0 {
		return b, errFlyInvalid
	}
	b.LocationKey = fmt.Sprintf("doc:%d", doc.ID)
	return b, nil
}

// The caller holds a share lock on the verified catalog revision and owns the outer transaction.
func FlyPublish(ctx context.Context, tx pgx.Tx, id, actor, source, price, total int64, upgrade bool) (int64, error) {
	store := NewStarGiftStore(tx)
	g, ok, e := store.CatalogGift(ctx, source)
	if e != nil || !ok || price < 1 || total < 1 || total > math.MaxInt32 {
		return 0, errFlyInvalid
	}
	var a domain.StarGiftAnimation
	e = tx.QueryRow(ctx, `SELECT animation_json,animation_sha256,source_name,source_format,width,height,frame_rate,in_point,out_point FROM star_gift_catalog_revisions WHERE id=$1`, g.RevisionID).Scan(&a.JSON, &a.SHA256, &a.SourceName, &a.SourceFormat, &a.Width, &a.Height, &a.FrameRate, &a.InPoint, &a.OutPoint)
	if e != nil {
		return 0, e
	}
	blob, e := flyCopyArt(ctx, tx, &g.Sticker)
	if e != nil {
		return 0, e
	}
	by := fmt.Sprintf("flygram:%d", actor)
	cmd := fmt.Sprintf("fly145-%d", id)
	entry, e := store.CreateCatalogRevision(ctx, domain.StarGiftCatalogWrite{Title: g.Title, Stars: price, Enabled: true, Document: g.Sticker, Blob: blob, Animation: a, Limited: true, AvailabilityTotal: int(total), AvailabilityRemains: int(total), Actor: by, CommandID: cmd})
	if e != nil {
		return 0, e
	}
	if upgrade {
		rev, found, err := store.ActiveCollectibleRevision(ctx, source)
		if err != nil || !found {
			return 0, errFlyInvalid
		}
		for _, group := range [][]domain.StarGiftCollectibleAttribute{rev.Models, rev.Patterns} {
			for i := range group {
				if group[i].Document == nil || group[i].Animation == nil {
					return 0, errFlyInvalid
				}
				b, e := flyCopyArt(ctx, tx, group[i].Document)
				if e != nil {
					return 0, e
				}
				group[i].Blob = &b
				// Catalog reads return animation JSON and immutable blob metadata.
				// Rebuild TGS for the native write validator, retaining the original blob.
				var buf bytes.Buffer
				z := gzip.NewWriter(&buf)
				if _, e = z.Write(group[i].Animation.JSON); e != nil {
					return 0, e
				}
				if e = z.Close(); e != nil {
					return 0, e
				}
				group[i].Animation.TGS = buf.Bytes()
			}
		}
		_, err = store.PublishCollectibleRevision(ctx, domain.StarGiftCollectibleWrite{GiftID: entry.Gift.ID, UpgradeStars: rev.UpgradeStars, SupplyTotal: int(total), SlugPrefix: fmt.Sprintf("fly%d", entry.Gift.ID), Models: rev.Models, Patterns: rev.Patterns, Backdrops: rev.Backdrops, Actor: by, CommandID: cmd + "-pool"})
		if err != nil {
			return 0, err
		}
	}
	return entry.Gift.ID, nil
}

type flyRow = map[string]any

func flyTradeList(ctx context.Context, tx pgx.Tx, uid int64, cursor string) (flyRow, error) {
	rows, e := tx.Query(ctx, `SELECT t.id::text, t.state, u.id,
 CASE WHEN u.deleted_at IS NULL THEN COALESCE(NULLIF('@'||NULLIF(u.username,''),'@'),TRIM(CONCAT_WS(' ',u.first_name,u.last_name))) ELSE 'Удалённый аккаунт' END,
 t.initiator=$1, CASE WHEN t.initiator=$1 THEN t.initiator_approved ELSE t.recipient_approved END
 FROM flygram_trades t JOIN users u ON u.id=CASE WHEN t.initiator=$1 THEN t.recipient ELSE t.initiator END WHERE (initiator=$1 OR recipient=$1) AND ($2::text='' OR (t.updated_at,t.id)<(SELECT updated_at,id FROM flygram_trades WHERE id=NULLIF($2,'')::uuid AND (initiator=$1 OR recipient=$1))) ORDER BY t.updated_at DESC,t.id DESC LIMIT 16`, uid, cursor)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := flyRow{}
	items := []flyRow{}
	for rows.Next() {
		if len(items) == 15 {
			out["next"] = items[14]["id"]
			break
		}
		var id, state, name string
		var outgoing, approved bool
		var other int64
		if e = rows.Scan(&id, &state, &other, &name, &outgoing, &approved); e != nil {
			return nil, e
		}
		name = strings.Join(strings.Fields(name)," ")
		if name == "" { name = fmt.Sprintf("ID %d",other) }
		label := "Входящее"
		if outgoing { label = "Исходящее" }
		if approved && state=="open" {label = "Вы подтвердили"}
		items = append(items, flyRow{"id": id, "label": name + " · " + label, "state":state})
	}
	out["items"] = items
	return out, rows.Err()
}

// The same serializable transaction locks the offer, ownership records and both wallets.
// Store methods start pgx savepoints. Only the RPC caller can commit the outer transaction.
func FlyTrade(ctx context.Context, tx pgx.Tx, pair [2]int64, uid int64, action, id string, version int, key [8]byte, session int64, proof [32]byte, payments bool) (flyRow, error) {
	if uid <= 0 || pair[0] == pair[1] || (uid != pair[0] && uid != pair[1]) {
		return nil, errFlyInvalid
	}
	if action == "trades" {
		return flyTradeList(ctx, tx, uid, id)
	}
	var a, b, amount int64
	var va, vb bool
	var rev int
	var state string
	var left, right []byte
	err := tx.QueryRow(ctx, `SELECT t.id::text,t.initiator,t.recipient,t.revision,t.initiator_approved,t.recipient_approved,t.state,r.offered,r.requested,r.gram_units
 FROM flygram_trades t JOIN flygram_trade_revisions r ON r.trade_id=t.id AND r.revision=t.revision
 WHERE t.id=$1::uuid AND (t.initiator=$2 OR t.recipient=$2) FOR UPDATE OF t,r`, id, uid).Scan(&id, &a, &b, &rev, &va, &vb, &state, &left, &right, &amount)
	if err != nil {
		return nil, err
	}
	if (pair != [2]int64{a, b} && pair != [2]int64{b, a}) || (action != "trade" && version != rev) {
		return nil, errFlyInvalid
	}
	result := func(msg string) flyRow { return flyRow{"status": msg, "version": rev, "summary": msg} }
	if state == "completed" {
		return result("Сделка завершена"), nil
	}
	if state == "cancelled" {
		return result("Сделка отклонена"), nil
	}
	if state != "open" {
		return nil, errFlyInvalid
	}
	if action == "reject" {
		_, err = tx.Exec(ctx, "UPDATE flygram_trades SET state='cancelled',updated_at=now() WHERE id=$1", id)
		return result("Сделка отклонена"), err
	}
	if err = lockUsersForUpdate(ctx, tx, a, b); err != nil {
		return nil, err
	}
	var active int
	err = tx.QueryRow(ctx, `SELECT count(*) FROM users u WHERE u.id IN ($1,$2) AND u.deleted_at IS NULL AND NOT u.is_bot
 AND NOT EXISTS (SELECT 1 FROM account_restrictions r WHERE r.user_id=u.id AND r.frozen)`, a, b).Scan(&active)
	if err != nil || active != 2 {
		return nil, errFlyInvalid
	}
	contacts := NewContactStore(tx)
	for _, p := range [][2]int64{{a, b}, {b, a}} {
		blocked, e := contacts.IsBlocked(ctx, p[0], p[1])
		if e != nil || blocked {
			return nil, errFlyInvalid
		}
	}
	var sides [2][][]int64
	if json.Unmarshal(left, &sides[0]) != nil || json.Unmarshal(right, &sides[1]) != nil || len(sides[0])+len(sides[1]) == 0 ||
		(len(sides[0]) == 0 && amount <= 0) || (len(sides[1]) == 0 && amount >= 0) || amount == math.MinInt64 || (!payments && amount != 0) {
		return nil, errFlyInvalid
	}
	now := int(time.Now().Unix())
	payer, payee := a, b
	if amount < 0 {
		amount = -amount
		payer, payee = b, a
	}
	first := 0
	if uid == b {
		first = 1
	}
	peer := [2]domain.Peer{{Type: domain.PeerTypeUser, ID: a}, {Type: domain.PeerTypeUser, ID: b}}
	var lines [2][]string
	seen := map[int64]bool{}
	type move struct {
		req    domain.StarGiftTransferRequest
		unique int64
	}
	var moves []move
	prefix := fmt.Sprintf("fly:%s:%d", id, rev)
	for i, refs := range sides {
		if len(refs) > 20 {
			return nil, errFlyInvalid
		}
		for _, v := range refs {
			if (len(v) != 2 && len(v) != 3) || v[0] <= 0 || seen[v[0]] || v[1] < 1 || v[1] > math.MaxInt32 {
				return nil, errFlyInvalid
			}
			seen[v[0]] = true
			ref := domain.SavedStarGiftRef{Owner: peer[i], MsgID: int(v[1])}
			var fee int64
			if len(v) == 3 {
				fee = v[2]
			}
			saved, gift, e := lockTransferableStarGift(ctx, tx, peer[i].ID, ref, now)
			if e != nil || saved.MsgID != ref.MsgID || gift.ID != v[0] || fee < 0 || saved.TransferStars != fee || gift.ResellAmount != nil || ensureNoStarGiftMarketConflict(ctx, tx, gift.ID) != nil {
				return nil, errFlyInvalid
			}
			lines[i] = append(lines[i], fmt.Sprintf("%s #%d · %s (%d‰) · %s · %s · ID %d", gift.Title, gift.Num, gift.Model.Name, gift.Model.RarityPermille, gift.Pattern.Name, gift.Backdrop.Name, gift.ID))
			if fee > 0 {
				lines[i] = append(lines[i], fmt.Sprintf("Комиссия отправителя: %d ⭐", fee))
			}
			moves = append(moves, move{domain.StarGiftTransferRequest{ChargeStars: fee, ActorUserID: peer[i].ID, Ref: ref, To: peer[1-i], Date: now, CommandKey: fmt.Sprintf("%s:%d", prefix, gift.ID)}, gift.ID})
		}
		if amount > 0 && peer[i].ID == payer {
			value := fmt.Sprintf("%d.%09d", amount/1000000000, amount%1000000000)
			lines[i] = append(lines[i], strings.TrimSuffix(strings.TrimRight(value,"0"),".")+" GRAM")
		}
	}
	mine, other := va, vb
	if uid == b {
		mine, other = vb, va
	}
	payment := amount != 0 && payer == uid
	canConfirm := !mine && (!payment || other)
	if action == "trade" {
		status := "Подтвердите условия"
		if mine || !canConfirm {
			status = "Ожидаем подтверждения партнёра"
		} else if other {
			status = "Вторая сторона согласна. Подтверждение завершит сделку."
		}
		return flyRow{"version": rev, "open": true, "confirm": canConfirm, "payment": payment,
			"summary": fmt.Sprintf("Партнёр · ID %d\n\nОтдаёте\n%s\n\nПолучаете\n%s\n\n%s", peer[1-first].ID, strings.Join(lines[first], "\n"), strings.Join(lines[1-first], "\n"), status)}, nil
	}
	if action != "approve" || !canConfirm {
		return nil, errFlyInvalid
	}
	if uid == a {
		va = true
	} else {
		vb = true
	}
	msg := "Подтверждено. Ожидаем подтверждения партнёра."
	if va && vb {
		if amount != 0 && (!payment || proof == ([32]byte{})) {
			return nil, errFlyInvalid
		}
		messages := NewMessageStore(tx)
		gifts := NewStarGiftLifecycleStore(tx, messages, 0)
		for _, m := range moves {
			res, e := gifts.TransferStarGift(ctx, m.req)
			if e != nil {
				return nil, e
			}
			if res.Duplicate || res.Unique.ID != m.unique || res.Unique.Owner != m.req.To {
				return nil, errFlyInvalid
			}
		}
		if amount != 0 {
			res, e := NewWalletTransferStore(tx, messages, 0).TransferWalletGram(ctx, domain.WalletGramTransferRequest{AuthorizationHash: proof, FromUserID: payer, ToUserID: payee, AmountNanoton: amount, Reason: domain.StarsReasonTransfer, Date: now, Title: "FlyGram", Comment: "Обмен подарками", CommandKey: prefix, OriginAuthKeyID: key, OriginSessionID: session})
			if e != nil {
				return nil, e
			}
			if res.Duplicate {
				return nil, errFlyInvalid
			}
		}
		state = "completed"
		msg = "Сделка завершена"
	}
	_, err = tx.Exec(ctx, "UPDATE flygram_trades SET initiator_approved=$2,recipient_approved=$3,state=$4,updated_at=now() WHERE id=$1", id, va, vb, state)
	return result(msg), err
}
