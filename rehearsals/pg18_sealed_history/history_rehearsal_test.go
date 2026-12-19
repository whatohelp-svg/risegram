package postgres

import (
	"context"
	"errors"
	"fmt"
	"os"
	"reflect"
	"testing"
	"time"

	"telesrv/internal/domain"
)

// This package-overlay test is intentionally tied to the address of its ephemeral
// CI service. It is not an operator command and never accepts target IDs.
func TestFlyGramSyntheticHistoryReset(t *testing.T) {
	const dsn = "postgres://rehearsal:fixture-only@127.0.0.1:5432/flygram_history_rehearsal_test?sslmode=disable"
	if os.Getenv("TELESRV_TEST_POSTGRES_DSN") != dsn {
		t.Fatal("requires the isolated history rehearsal PostgreSQL service")
	}
	pool := testPool(t)
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	suffix := randomSuffix(t)
	// The entire dedicated localhost database is discarded by the CI runner.
	users := NewUserStore(pool)
	owner := createTestUser(t, ctx, users, "+1996"+suffix+"01", "Fixture creator", "")
	friend := createTestUser(t, ctx, users, "+1996"+suffix+"02", "Fixture moderator", "")
	viewer := createTestUser(t, ctx, users, "+1996"+suffix+"03", "Fixture member", "")
	const when = 1700000600
	channels := NewChannelStore(pool)
	registry := NewCollectibleUsernameStore(pool)

	type kept struct {
		id        int64
		access    int64
		aliases   []string
		members   []domain.ChannelMember
		beforePts int
		messageCount int
		auditMaxID int64
		auditBefore string
	}
	makeKept := func(name string, aliases []string, broadcast bool, messageCount int) kept {
		t.Helper()
		created, err := channels.CreateChannel(ctx, domain.CreateChannelRequest{
			CreatorUserID: owner.ID, Title: name, Broadcast: broadcast, Megagroup: !broadcast,
			MemberUserIDs: []int64{friend.ID, viewer.ID}, Date: when,
		})
		if err != nil {
			t.Fatalf("create kept fixture: %v", err)
		}
		k := kept{id: created.Channel.ID, access: created.Channel.AccessHash, aliases: aliases, messageCount: messageCount}
		if _, err := channels.UpdateUsername(ctx, domain.UpdateChannelUsernameRequest{
			UserID: owner.ID, ChannelID: k.id, Username: aliases[0],
		}); err != nil {
			t.Fatalf("assign editable fixture alias: %v", err)
		}
		peer := domain.Peer{Type: domain.PeerTypeChannel, ID: k.id}
		for _, alias := range aliases[1:] {
			if _, made, err := registry.MintCollectibleUsername(ctx, mintRequest(alias, peer, "")); err != nil || !made {
				t.Fatalf("mint fixture alias: made=%v err=%v", made, err)
			}
		}
		if _, err := channels.EditChannelAdmin(ctx, domain.EditChannelAdminRequest{
			UserID: owner.ID, ChannelID: k.id, MemberID: friend.ID,
			AdminRights: domain.ChannelAdminRights{DeleteMessages: true}, Date: when + 1,
		}); err != nil {
			t.Fatalf("assign fixture moderator: %v", err)
		}
		for i := 0; i < messageCount; i++ {
			if _, err := channels.SendChannelMessage(ctx, domain.SendChannelMessageRequest{
				UserID: owner.ID, ChannelID: k.id, RandomID: int64(301 + i), Message: "old fixture history", Date: when + 2 + i,
			}); err != nil {
				t.Fatalf("seed fixture message: %v", err)
			}
		}
		for _, uid := range []int64{owner.ID, friend.ID, viewer.ID} {
			view, err := channels.GetChannel(ctx, uid, k.id)
			if err != nil {
				t.Fatalf("snapshot member view: %v", err)
			}
			k.members = append(k.members, view.Self)
			k.beforePts = view.Channel.Pts
		}
		if err := pool.QueryRow(ctx, `
SELECT COALESCE(max(id),0), COALESCE(jsonb_agg(to_jsonb(a) ORDER BY a.id)::text,'[]')
FROM channel_admin_log_events a WHERE a.channel_id=$1`, k.id).Scan(&k.auditMaxID, &k.auditBefore); err != nil {
			t.Fatalf("snapshot fixture audit: %v", err)
		}
		return k
	}
	group := makeKept("Kept fictional supergroup", []string{"fixturechat" + suffix, "fixturegroup" + suffix}, false, domain.MaxDeleteHistoryBatch+2)
	broadcast := makeKept("Kept fictional broadcast", []string{"fixturenews" + suffix}, true, 3)
	if group.id == broadcast.id {
		t.Fatal("retained fixtures must have distinct peer IDs")
	}

	auth := NewAuthorizationStore(pool)
	var beforeAuthorizations []domain.Authorization
	for i := 0; i < 2; i++ {
		key := saveTempIdentityTestAuthKey(t, ctx, pool, NewAuthKeyStore(pool), 0)
		if err := auth.Bind(ctx, domain.Authorization{AuthKeyID: key, UserID: owner.ID}); err != nil {
			t.Fatalf("seed independent same-account auth: %v", err)
		}
		a, found, err := auth.ByAuthKey(ctx, key)
		if err != nil || !found {
			t.Fatalf("snapshot authorization: found=%v err=%v", found, err)
		}
		beforeAuthorizations = append(beforeAuthorizations, a)
	}
	// A synthetic ordinary gift is anchored to a separate, protected service
	// conversation. It is not safe to blindly clear gift-linked history.
	messages := NewMessageStore(pool)
	protected, err := messages.SendPrivateText(ctx, domain.SendPrivateTextRequest{
		SenderUserID: friend.ID, RecipientUserID: owner.ID, RandomID: 399,
		Message: "protected ordinary gift reference fixture", Date: when + 4,
	})
	if err != nil {
		t.Fatalf("seed protected gift-linked message: %v", err)
	}
	// Use the same native catalog creation as upstream but omit its individual
	// teardown: catalog/revision references are cyclic and the whole synthetic
	// database is already destroyed by CI.
	docID := time.Now().UnixNano() & 0x7fffffffffffffff
	entry, err := NewStarGiftStore(pool).CreateCatalogRevision(ctx, domain.StarGiftCatalogWrite{
		Stars: 50, ConvertStars: 50, Enabled: true,
		Document: domain.Document{
			ID: docID, AccessHash: docID + 1, MimeType: "application/x-tgsticker", Size: 4, DCID: 2,
			Attributes: []domain.DocumentAttribute{{Kind: domain.DocAttrSticker}},
		},
		Blob: postgresTestBlob("doc:"+fmt.Sprint(docID), "history-protected-gift", 4, "application/x-tgsticker"),
		Animation: domain.StarGiftAnimation{
			JSON: []byte(`{"v":"5.7","w":512,"h":512,"fr":30,"ip":0,"op":30,"layers":[{}]}`),
			SHA256: make([]byte, 32), SourceFormat: domain.StarGiftAnimationTGS, Width: 512, Height: 512,
		},
		Actor: "test", CommandID: "history-protected-gift-" + suffix,
	})
	if err != nil {
		t.Fatalf("create fixture catalog revision: %v", err)
	}
	giftID := entry.Gift.ID
	var revisionID int64
	if err := pool.QueryRow(ctx, `SELECT id FROM star_gift_catalog_revisions WHERE gift_id=$1 ORDER BY revision DESC LIMIT 1`, giftID).Scan(&revisionID); err != nil {
		t.Fatalf("lookup fixture catalog revision: %v", err)
	}
	giftRef := domain.SavedStarGiftRef{
		Owner: domain.Peer{Type: domain.PeerTypeUser, ID: owner.ID}, MsgID: protected.RecipientMessage.ID,
	}
	var savedGiftID int64
	if err := pool.QueryRow(ctx, `
INSERT INTO peer_star_gifts (owner_peer_type,owner_peer_id,msg_id,gift_id,gift_date,catalog_revision_id,lifecycle_status,converted)
VALUES ('user',$1,$2,$3,0,$4,'active',false) RETURNING id`, owner.ID, giftRef.MsgID, giftID, revisionID).Scan(&savedGiftID); err != nil {
		t.Fatalf("seed protected ordinary gift: %v", err)
	}
	if _, made, err := registry.MintCollectibleUsername(ctx, mintRequest("fixtureowner"+suffix, giftRef.Owner, "")); err != nil || !made {
		t.Fatalf("seed protected user collectible name: made=%v err=%v", made, err)
	}
	ownerAliases := registryRows(t, pool, giftRef.Owner)

	stars := NewStarsStore(pool)
	if _, _, err := stars.EnsureGrant(ctx, owner.ID, 1000, when); err != nil {
		t.Fatalf("seed protected balance: %v", err)
	}
	var ledgerBefore string
	if err := pool.QueryRow(ctx, `SELECT COALESCE(jsonb_agg(to_jsonb(s) ORDER BY to_jsonb(s)::text)::text,'[]') FROM stars_transactions s WHERE user_id=$1`, owner.ID).Scan(&ledgerBefore); err != nil {
		t.Fatalf("snapshot Stars receipts: %v", err)
	}

	for _, k := range []kept{group, broadcast} {
		if _, err := channels.DeleteChannelHistory(ctx, domain.DeleteChannelHistoryRequest{
			UserID: viewer.ID, ChannelID: k.id, ForEveryone: true, Date: when + 10,
		}); !errors.Is(err, domain.ErrChannelAdminRequired) {
			t.Fatalf("unprivileged clear not rejected: %v", err)
		}
		lastPTS, rounds, deleted := k.beforePts, 0, 0
		for {
			rounds++
			if rounds > 5 {
				t.Fatal("native channel clear did not converge")
			}
			res, err := channels.DeleteChannelHistory(ctx, domain.DeleteChannelHistoryRequest{
				UserID: owner.ID, ChannelID: k.id, ForEveryone: true, Date: when + k.messageCount + 20 + rounds,
			})
			if err != nil || len(res.DeletedIDs) == 0 || res.Event.Pts <= lastPTS {
				t.Fatalf("native history round %d: offset=%d deleted=%d pts=%d err=%v",
					rounds, res.Offset, len(res.DeletedIDs), res.Event.Pts, err)
			}
			if rounds == 1 && k.messageCount > domain.MaxDeleteHistoryBatch &&
				(res.Offset != 1 || len(res.DeletedIDs) != domain.MaxDeleteHistoryBatch) {
				t.Fatalf("expected bounded first page: offset=%d deleted=%d", res.Offset, len(res.DeletedIDs))
			}
			deleted += len(res.DeletedIDs)
			lastPTS = res.Event.Pts
			if res.Offset == 0 {
				if res.Channel.TopMessageID != 1 {
					t.Fatalf("kept top after clear = %d, want genesis", res.Channel.TopMessageID)
				}
				break
			}
		}
		if deleted < k.messageCount || (k.messageCount > domain.MaxDeleteHistoryBatch && rounds < 2) {
			t.Fatalf("history coverage incomplete: sent=%d deleted=%d rounds=%d", k.messageCount, deleted, rounds)
		}
		t.Logf("cleared fixture peer: native sends=%d deleted=%d rounds=%d", k.messageCount, deleted, rounds)
		for _, alias := range k.aliases {
			resolved, found, err := channels.ResolvePublicChannelUsername(ctx, viewer.ID, alias)
			if err != nil || !found || resolved.ID != k.id || resolved.AccessHash != k.access {
				t.Fatalf("retained alias resolution failed: exists=%v id=%d error=%v", found, resolved.ID, err)
			}
		}
		for _, prior := range k.members {
			view, err := channels.GetChannel(ctx, prior.UserID, k.id)
			if err != nil || view.Forbidden || view.Self.Role != prior.Role || view.Self.Status != prior.Status ||
				!reflect.DeepEqual(view.Self.AdminRights, prior.AdminRights) || view.Dialog.TopMessageID != 1 {
				t.Fatalf("retained membership or visible dialog changed: role=%s status=%s top=%d error=%v",
					view.Self.Role, view.Self.Status, view.Dialog.TopMessageID, err)
			}
			history, err := channels.ListChannelHistory(ctx, prior.UserID, domain.ChannelHistoryFilter{ChannelID: k.id, Limit: 10})
			if err != nil || len(history.Messages) != 1 || history.Messages[0].ID != 1 || history.Messages[0].Action == nil {
				t.Fatalf("retained history is not genesis-only: count=%d err=%v", len(history.Messages), err)
			}
		}
		var auditAfter string
		if err := pool.QueryRow(ctx, `
SELECT COALESCE(jsonb_agg(to_jsonb(a) ORDER BY a.id)::text,'[]')
FROM channel_admin_log_events a WHERE a.channel_id=$1 AND a.id <= $2`, k.id, k.auditMaxID).Scan(&auditAfter); err != nil || auditAfter != k.auditBefore {
			t.Fatalf("existing fixture audit changed: err=%v", err)
		}
	}

	old, err := channels.CreateChannel(ctx, domain.CreateChannelRequest{
		CreatorUserID: owner.ID, Title: "Discarded fictional chat", Megagroup: true,
		MemberUserIDs: []int64{viewer.ID}, Date: when + 8,
	})
	if err != nil {
		t.Fatalf("create non-kept fixture: %v", err)
	}
	if old.Channel.ID == group.id || old.Channel.ID == broadcast.id {
		t.Fatal("non-kept fixture collides with retained IDs")
	}
	closed, err := channels.DeleteChannel(ctx, domain.DeleteChannelRequest{UserID: owner.ID, ChannelID: old.Channel.ID})
	if err != nil || !closed.Channel.Deleted || closed.Channel.ID != old.Channel.ID {
		t.Fatalf("native non-kept close did not soft-delete: %v", err)
	}

	firstPrivateBox := 0
	for i := 0; i < 3; i++ {
		sent, err := messages.SendPrivateText(ctx, domain.SendPrivateTextRequest{
			SenderUserID: owner.ID, RecipientUserID: viewer.ID, RandomID: int64(401 + i),
			Message: fmt.Sprintf("old private fixture %d", i), Date: when + 5 + i,
		})
		if err != nil {
			t.Fatalf("seed private history: %v", err)
		}
		if i == 0 {
			firstPrivateBox = sent.SenderMessage.ID
		}
	}
	// Introduce a one-sided historical gap before revoke; the other mailbox
	// must also lose copies we had hidden earlier.
	peer := domain.Peer{Type: domain.PeerTypeUser, ID: viewer.ID}
	local, err := messages.DeleteHistory(ctx, domain.DeleteHistoryRequest{OwnerUserID: owner.ID, Peer: peer, MaxID: firstPrivateBox, Date: when + 12})
	if err != nil || len(local.Deleted) == 0 {
		t.Fatalf("seed one-sided deletion: err=%v", err)
	}
	for attempt := 0; ; attempt++ {
		if attempt == 5 {
			t.Fatal("native revoke did not converge")
		}
		res, err := messages.DeleteHistory(ctx, domain.DeleteHistoryRequest{
			OwnerUserID: owner.ID, Peer: peer, Revoke: true, Date: when + 13,
		})
		if err != nil {
			t.Fatalf("both-sided revoke: %v", err)
		}
		if res.Offset == 0 {
			break
		}
	}
	for _, pair := range [][2]int64{{owner.ID, viewer.ID}, {viewer.ID, owner.ID}} {
		history, err := messages.ListByUser(ctx, pair[0], domain.MessageFilter{
			HasPeer: true, Peer: domain.Peer{Type: domain.PeerTypeUser, ID: pair[1]}, Limit: 10,
		})
		if err != nil || len(history.Messages) != 0 {
			t.Fatalf("private mailbox still visible: count=%d err=%v", len(history.Messages), err)
		}
	}
	for _, previous := range beforeAuthorizations {
		a, found, err := auth.ByAuthKey(ctx, previous.AuthKeyID)
		if err != nil || !found || !reflect.DeepEqual(previous, a) {
			t.Fatalf("fixture authorization changed: found=%v err=%v", found, err)
		}
	}
	saved, exists, err := NewStarGiftStore(pool).GetByRef(ctx, giftRef)
	if err != nil || !exists || saved.ID != savedGiftID || !saved.LifecycleStatus.Live() {
		t.Fatalf("protected ordinary gift changed: exists=%v err=%v", exists, err)
	}
	if after := registryRows(t, pool, giftRef.Owner); !reflect.DeepEqual(ownerAliases, after) {
		t.Fatal("protected user's collectible name registry changed")
	}
	keptHistory, err := messages.ListByUser(ctx, owner.ID, domain.MessageFilter{
		HasPeer: true, Peer: domain.Peer{Type: domain.PeerTypeUser, ID: friend.ID}, Limit: 10,
	})
	if err != nil || len(keptHistory.Messages) != 1 || keptHistory.Messages[0].ID != giftRef.MsgID {
		t.Fatalf("protected gift reference no longer visible: err=%v", err)
	}
	var ledgerAfter string
	if bal, err := stars.GetBalance(ctx, owner.ID); err != nil || bal.Balance != 1000 {
		t.Fatalf("fixture Stars balance changed: %d err=%v", bal.Balance, err)
	}
	if err := pool.QueryRow(ctx, `SELECT COALESCE(jsonb_agg(to_jsonb(s) ORDER BY to_jsonb(s)::text)::text,'[]') FROM stars_transactions s WHERE user_id=$1`, owner.ID).Scan(&ledgerAfter); err != nil || ledgerBefore != ledgerAfter {
		t.Fatalf("fixture ledger changed: err=%v", err)
	}
}
