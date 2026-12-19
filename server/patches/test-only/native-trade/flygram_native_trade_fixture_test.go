package postgres

import (
	"context"
	"fmt"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"

	"telesrv/internal/domain"
)

// FlyGram's owned CI overlay: this is a fixture, not an application entry point.
func flyGramNativeTradeRollbackFixture(t *testing.T, ctx context.Context, pool *pgxpool.Pool, lifecycle *StarGiftLifecycleStore, giftReq domain.StarGiftTransferRequest, uniqueID, savedID int64) {
	t.Helper()
	origin, target := giftReq.ActorUserID, giftReq.To.ID
	const gramUnits int64 = 7
	// Register synthetic spending authorization through the existing native
	// test helper. The real wallet store still consumes and validates it.
	f := newAuthorizedWalletTransferStore(t, pool, NewMessageStore(pool))
	walletReq, err := f.prepare(ctx, domain.WalletGramTransferRequest{
		FromUserID: origin, ToUserID: target, AmountNanoton: gramUnits,
		Reason: domain.StarsReasonTransfer, Date: giftReq.Date,
		CommandKey: "flygram-trade-fixture-gram-" + giftReq.CommandKey,
	})
	if err != nil {
		t.Fatalf("prepare fixture GRAM transfer: %v", err)
	}
	command := fmt.Sprintf("%s:ref:%d:%d", giftReq.CommandKey, origin, giftReq.Ref.MsgID)

	const snapshotSQL = "SELECT " +
		"(SELECT owner_peer_id FROM unique_star_gifts WHERE id=$1)," +
		"(SELECT owner_peer_id FROM peer_star_gifts WHERE id=$2)," +
		"(SELECT msg_id FROM peer_star_gifts WHERE id=$2)," +
		"(SELECT count(*) FROM star_gift_user_message_refs WHERE saved_gift_id=$2)," +
		"(SELECT count(*) FROM star_gift_transfer_commands WHERE command_key=$5)," +
		"(SELECT count(*) FROM wallet_gram_commands WHERE command_key=$6)," +
		"(SELECT count(*) FROM message_boxes WHERE owner_user_id IN ($3,$4))," +
		"(SELECT count(*) FROM ton_transactions WHERE user_id IN ($3,$4))," +
		"COALESCE((SELECT balance_nanoton FROM ton_balances WHERE user_id=$3),0)," +
		"COALESCE((SELECT balance_nanoton FROM ton_balances WHERE user_id=$4),0)"
	readPoolSnapshot := func() [10]int64 {
		t.Helper()
		var a [10]int64
		err := pool.QueryRow(ctx, snapshotSQL, uniqueID, savedID, origin, target, command, walletReq.CommandKey).
			Scan(&a[0], &a[1], &a[2], &a[3], &a[4], &a[5], &a[6], &a[7], &a[8], &a[9])
		if err != nil {
			t.Fatalf("read native fixture snapshot: %v", err)
		}
		return a
	}
	before := readPoolSnapshot()
	if before[0] != origin || before[1] != origin || before[2] != int64(giftReq.Ref.MsgID) || before[4] != 0 || before[5] != 0 || before[8] < gramUnits {
		t.Fatalf("fixture not isolated or incorrectly seeded: %+v", before)
	}

	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	// Always use the native message store bound to this transaction, so message
	// boxes, allocation, update events, and outboxes cannot commit separately.
	messages := NewMessageStore(tx)
	giftStore := *lifecycle
	giftStore.db, giftStore.messages = tx, messages
	walletStore := NewWalletTransferStore(tx, messages, 0)
	gift, err := giftStore.TransferStarGift(ctx, giftReq)
	if err != nil || gift.Unique.ID != uniqueID || gift.Unique.Owner != giftReq.To ||
		gift.Saved.MsgID <= 0 || gift.Send.RecipientMessage.ID != gift.Saved.MsgID {
		t.Fatalf("native gift leg: %+v (%v)", gift, err)
	}
	replayGift, err := giftStore.TransferStarGift(ctx, giftReq)
	if err != nil || !replayGift.Duplicate || replayGift.Send.RecipientMessage.ID != gift.Send.RecipientMessage.ID {
		t.Fatalf("native gift retry: %+v (%v)", replayGift, err)
	}
	gram, err := walletStore.TransferWalletGram(ctx, walletReq)
	if err != nil || gram.TransactionID <= 0 {
		t.Fatalf("native GRAM leg: %+v (%v)", gram, err)
	}
	replayGram, err := walletStore.TransferWalletGram(ctx, walletReq)
	if err != nil || !replayGram.Duplicate || replayGram.TransactionID != gram.TransactionID {
		t.Fatalf("native GRAM retry: %+v (%v)", replayGram, err)
	}

	newGift, found, err := NewStarGiftStore(tx).GetByRef(ctx, domain.SavedStarGiftRef{Owner: giftReq.To, MsgID: gift.Saved.MsgID})
	if err != nil || !found || newGift.ID != savedID {
		t.Fatalf("new owner-side reference: %+v (%v, %v)", newGift, found, err)
	}
	var inside [10]int64
	err = tx.QueryRow(ctx, snapshotSQL, uniqueID, savedID, origin, target, command, walletReq.CommandKey).
		Scan(&inside[0], &inside[1], &inside[2], &inside[3], &inside[4], &inside[5], &inside[6], &inside[7], &inside[8], &inside[9])
	if err != nil {
		t.Fatalf("read uncommitted native fixture snapshot: %v", err)
	}
	if inside[0] != target || inside[1] != target || inside[2] != int64(gift.Saved.MsgID) ||
		inside[3] < before[3] || inside[4] != 1 || inside[5] != 1 ||
		inside[6] != before[6]+4 || inside[7] != before[7]+2 ||
		inside[8] != before[8]-gramUnits || inside[9] != before[9]+gramUnits {
		t.Fatalf("unexpected native effects: before=%+v inside=%+v", before, inside)
	}
	if outside := readPoolSnapshot(); outside != before {
		t.Fatalf("open transaction leaked changes: before=%+v outside=%+v", before, outside)
	}
	if err := tx.Rollback(ctx); err != nil {
		t.Fatalf("rollback outer trade transaction: %v", err)
	}
	if after := readPoolSnapshot(); after != before {
		t.Fatalf("rollback left native effects: before=%+v after=%+v", before, after)
	}
	t.Log("native gift, owner reference, GRAM postings, both receipt rows and both message pairs stayed inside the outer transaction; retries did not repeat them")
}
