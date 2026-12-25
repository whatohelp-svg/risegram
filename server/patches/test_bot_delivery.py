"""Exercise both recipient hooks and retries with the upstream lifecycle fixture (CI only)."""
from pathlib import Path

p = Path("internal/store/postgres/star_gift_lifecycle_integration_test.go")
src = p.read_text()
setup = """seedRecipientBot := func() {
        t.Helper()
        if _, err := pool.Exec(ctx, "INSERT INTO bots(bot_user_id,owner_user_id,token_secret) VALUES($1,$2,'test-only')", owner.ID,buyer.ID); err != nil {
            t.Fatal(err)
        }
    }
    checkBotDelivery := func(msg domain.Message, sender int64) {
        t.Helper()
        var count int
        if err := pool.QueryRow(ctx, "SELECT count(*) FROM bot_api_updates WHERE bot_user_id=$1 AND message_id=$2 AND peer_id=$3 AND update_kind='message'",owner.ID,msg.ID,sender).Scan(&count); err != nil || count != 1 {
            t.Fatalf("expected one gift notification, got %d: %v", count, err)
        }
        if msg.From.ID != sender || msg.Peer != msg.From || msg.OwnerUserID != owner.ID || msg.Out || msg.Media == nil || msg.Media.ServiceAction == nil {
            t.Fatal("missing owner gift message")
        }
        a := msg.Media.ServiceAction
        switch {
        case a.StarGift != nil:
            if a.StarGift.FromUserID != sender || a.StarGift.PeerUserID != owner.ID {t.Fatal("wrong purchase scope")}
        case a.StarGiftUnique != nil:
            if !a.StarGiftUnique.Transferred || a.StarGiftUnique.FromUserID != sender || a.StarGiftUnique.Gift.Owner != ownerPeer {t.Fatal("wrong transfer scope")}
        default:
            t.Fatal("missing gift")
        }
        if _, err := pool.Exec(ctx, "DELETE FROM bot_api_updates WHERE bot_user_id=$1",owner.ID); err != nil {t.Fatal(err)}
        if _, err := pool.Exec(ctx, "DELETE FROM bots WHERE bot_user_id=$1",owner.ID); err != nil {t.Fatal(err)}
    }
    seedRecipientBot()
    """
for anchor, code in [
    ("purchaseReq := issueLifecyclePurchaseForm(t, ctx, lifecycle,", setup),
    ("verifyPrepaidViewerProjectionMigrationNoop(t, ctx, pool, purchased.Saved.ID", "checkBotDelivery(purchased.Send.RecipientMessage,buyer.ID)"),
    ("transferred, err := lifecycle.TransferStarGift(ctx, domain.StarGiftTransferRequest{ActorUserID: resaleBuyer.ID", "seedRecipientBot()"),
    ("const historicalOwnerMessageID =", "checkBotDelivery(transferred.Send.RecipientMessage,resaleBuyer.ID)"),
]:
    if anchor not in src:
        raise RuntimeError(anchor)
    src = src.replace(anchor, code + "\n    " + anchor, 1)
p.write_text(src)
