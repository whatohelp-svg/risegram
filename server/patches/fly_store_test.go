package postgres

import (
	"context"
	"fmt"
	"testing"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"telesrv/internal/domain"
)

func TestFlyNativeTradeRollbackAndReplay(t *testing.T) {
	pool := testPool(t)
	ctx := context.Background()
	suffix := randomSuffix(t)
	now := int(time.Now().Unix())
	users := NewUserStore(pool)
	buyer := createTestUser(t, ctx, users, "+1881"+suffix+"01", "GiftBuyer", "")
	owner := createTestUser(t, ctx, users, "+1881"+suffix+"02", "GiftOwner", "")
	ownerPeer := domain.Peer{Type: domain.PeerTypeUser, ID: owner.ID}

	stars := NewStarsStore(pool)
	for _, user := range []domain.User{buyer, owner} {
		if _, _, err := stars.EnsureGrant(ctx, user.ID, 10000, now); err != nil {
			t.Fatalf("grant stars to %d: %v", user.ID, err)
		}
	}

	gifts := NewStarGiftStore(pool)
	baseDocumentID := time.Now().UnixNano() & 0x7ffffffffffff000
	entry, err := gifts.CreateCatalogRevision(ctx, domain.StarGiftCatalogWrite{
		Title: "Lifecycle " + suffix, Stars: 50, ConvertStars: 20, Enabled: true,
		Document: collectibleTestDocument(baseDocumentID, "lifecycle.tgs"),
		Blob:     collectibleTestBlob(baseDocumentID, "lifecycle"), Animation: collectibleTestAnimation("lifecycle.tgs"),
		Actor: "integration", CommandID: "lifecycle-catalog-" + suffix,
	})
	if err != nil {
		t.Fatalf("create lifecycle catalog: %v", err)
	}
	if _, err := gifts.PublishCollectibleRevision(ctx, domain.StarGiftCollectibleWrite{
		GiftID: entry.Gift.ID, UpgradeStars: 100, SupplyTotal: 20, SlugPrefix: "life-" + suffix,
		Models: []domain.StarGiftCollectibleAttribute{
			{Kind: domain.StarGiftCollectibleModel, Name: "Base", RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000,
				Document: collectibleTestDocumentPtr(baseDocumentID+1, "model.tgs"), Blob: collectibleTestBlobPtr(baseDocumentID+1, "model"), Animation: collectibleTestAnimationPtr("model.tgs")},
			{Kind: domain.StarGiftCollectibleModel, Name: "Crafted", RarityKind: domain.StarGiftRarityLegendary, Crafted: true,
				Document: collectibleTestDocumentPtr(baseDocumentID+2, "crafted.tgs"), Blob: collectibleTestBlobPtr(baseDocumentID+2, "crafted"), Animation: collectibleTestAnimationPtr("crafted.tgs")},
			{Kind: domain.StarGiftCollectibleModel, Name: "Base Two", RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000,
				Document: collectibleTestDocumentPtr(baseDocumentID+4, "model-two.tgs"), Blob: collectibleTestBlobPtr(baseDocumentID+4, "model-two"), Animation: collectibleTestAnimationPtr("model-two.tgs")},
		},
		Patterns: []domain.StarGiftCollectibleAttribute{
			{Kind: domain.StarGiftCollectiblePattern, Name: "Orbit", RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000,
				Document: collectibleTestPatternDocumentPtr(baseDocumentID+3, "pattern.tgs"), Blob: collectibleTestBlobPtr(baseDocumentID+3, "pattern"), Animation: collectibleTestAnimationPtr("pattern.tgs")},
			{Kind: domain.StarGiftCollectiblePattern, Name: "Orbit Two", RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000,
				Document: collectibleTestPatternDocumentPtr(baseDocumentID+5, "pattern-two.tgs"), Blob: collectibleTestBlobPtr(baseDocumentID+5, "pattern-two"), Animation: collectibleTestAnimationPtr("pattern-two.tgs")},
		},
		Backdrops: []domain.StarGiftCollectibleAttribute{
			{Kind: domain.StarGiftCollectibleBackdrop, Name: "Night", BackdropID: 77, CenterColor: 0x112233, EdgeColor: 0x223344, PatternColor: 0x334455, TextColor: 0xffffff, RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000},
			{Kind: domain.StarGiftCollectibleBackdrop, Name: "Day", BackdropID: 78, CenterColor: 0xaabbcc, EdgeColor: 0x778899, PatternColor: 0xddeeff, TextColor: 0x111111, RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000},
		},
		Actor: "integration", CommandID: "lifecycle-pool-" + suffix,
	}); err != nil {
		t.Fatalf("publish lifecycle pool: %v", err)
	}
	tx, e := pool.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	defer tx.Rollback(ctx)
	newID, e := FlyPublish(ctx, tx, time.Now().UnixNano(), owner.ID, entry.Gift.ID, 75, 8, true)
	if e != nil {
		t.Fatalf("publish: %v", e)
	}
	if e = tx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	copy, ok, e := gifts.CatalogGift(ctx, newID)
	if e != nil || !ok || copy.ID == entry.Gift.ID || copy.Stars != 75 || copy.AvailabilityRemains != 8 || copy.UpgradeStars != 100 {
		t.Fatalf("bad clone %d %d %d %v", copy.Stars, copy.AvailabilityRemains, copy.UpgradeStars, e)
	}
	messages := NewMessageStore(pool)
	lifecycle := NewStarGiftLifecycleStore(pool, messages, 0)
	purchase := issueLifecyclePurchaseForm(t, ctx, lifecycle, domain.StarGiftPurchaseRequest{BuyerUserID: buyer.ID, To: ownerPeer, GiftID: newID, IncludeUpgrade: true, CommandKey: "buy-" + suffix, Date: now})
	bought, e := lifecycle.PurchaseStarGift(ctx, purchase)
	if e != nil {
		t.Fatal(e)
	}
	upgrades := NewStarGiftUpgradeStore(pool, messages, WithStarGiftLifecyclePolicy(domain.StarGiftLifecyclePolicy{TransferStars: 25, OfferMinStars: 1, CraftChancePermille: 500}))
	up, e := upgrades.UpgradeStarGift(ctx, domain.StarGiftUpgradeRequest{UserID: owner.ID, Ref: domain.SavedStarGiftRef{Owner: ownerPeer, MsgID: bought.Saved.MsgID}, RequirePrepaid: true, CommandKey: "up-" + suffix, Date: now})
	if e != nil {
		t.Fatal(e)
	}
	if _, e = pool.Exec(ctx, WinterDDL); e != nil {
		t.Fatal(e)
	}
	offerTx, e := pool.Begin(ctx)
	if e != nil {
		t.Fatal(e)
	}
	defer offerTx.Rollback(ctx)
	in := fmt.Sprintf(`{"Peer":"%d","Give":"%d","Amount":-500000000}`, buyer.ID, up.Unique.ID)
	data, e := FlyWinter(ctx, offerTx, owner.ID, "offer", in, 0, [8]byte{}, 0, [32]byte{}, true)
	if e != nil {
		t.Fatal(e)
	}
	id := data["id"].(string)
	for uid, want := range map[int64]string{owner.ID:"GiftBuyer · Исходящее",buyer.ID:"GiftOwner · Входящее"} {
        page, err := flyTradeList(ctx,offerTx,uid,"")
        if err != nil { t.Fatal(err) }
        items:=page["items"].([]flyRow)
        if len(items)!=1 || items[0]["label"]!=want || items[0]["state"]!="open" {t.Fatal(items)}
    }
    if !strings.Contains(data["summary"].(string),"0.5 GRAM") {t.Fatal(data)}
	if e = offerTx.Commit(ctx); e != nil {
		t.Fatal(e)
	}
	request := func(uid int64, action string, rev int, auth domain.WalletGramTransferRequest) error {
		tx, e := pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.Serializable})
		if e != nil {
			return e
		}
		defer tx.Rollback(ctx)
		_, e = FlyWinter(ctx, tx, uid, action, id, rev, auth.OriginAuthKeyID, auth.OriginSessionID, auth.AuthorizationHash, true)
		if e != nil {
			return e
		}
		return tx.Commit(ctx)
	}
	empty := domain.WalletGramTransferRequest{}
	if request(-1, "trade", 1, empty) == nil || request(owner.ID, "approve", 2, empty) == nil || request(buyer.ID, "approve", 1, empty) == nil {
		t.Fatal("forbidden action accepted")
	}
	if e = request(owner.ID, "trade", 1, empty); e != nil {
		t.Fatalf("review: %v", e)
	}
	if e = request(owner.ID, "approve", 1, empty); e != nil {
		t.Fatalf("first approval: %v", e)
	}
	fundWalletGram(t, ctx, pool, buyer.ID, 100)
	auth, e := newAuthorizedWalletTransferStore(t, pool, messages).prepare(ctx, domain.WalletGramTransferRequest{FromUserID: buyer.ID, ToUserID: owner.ID, AmountNanoton: 500000000})
	if e != nil {
		t.Fatal(e)
	}
	check := func(wantOwner, from, to int64) {
		u, found, e := gifts.UniqueByID(ctx, up.Unique.ID)
		if e != nil || !found || u.Owner.ID != wantOwner || walletGramBalance(t, ctx, pool, buyer.ID) != from || walletGramBalance(t, ctx, pool, owner.ID) != to {
			t.Fatalf("wrong ownership or balance, owner %d: %v", u.Owner.ID, e)
		}
	}
	if e = request(buyer.ID, "approve", 1, auth); e == nil {
		t.Fatal("overdraft accepted")
	} else {
		t.Logf("rolled back: %v", e)
	}
	check(owner.ID, 100, 0)
	fundWalletGram(t, ctx, pool, buyer.ID, 900000000)
	if e = request(buyer.ID, "approve", 1, auth); e != nil {
		t.Fatalf("settle: %v", e)
	}
	check(buyer.ID, 400000000, 500000000)
	if e = request(buyer.ID, "approve", 1, auth); e != nil {
		t.Fatal(e)
	}
	check(buyer.ID, 400000000, 500000000)
}

func TestFlyExchangeRoundTrip(t *testing.T) {
	ctx := context.Background()
	pool := testPool(t)
	user := createTestUser(t, ctx, NewUserStore(pool), "+1885"+randomSuffix(t)+"01", "Exchange", "")
	stars := NewStarsStore(pool)
	if _, _, e := stars.EnsureGrant(ctx, user.ID, 500, int(time.Now().Unix())); e != nil {
		t.Fatal(e)
	}
	fundWalletGram(t, ctx, pool, user.ID, 1000000000)
	store := NewStarGiftLifecycleStore(pool, NewMessageStore(pool), 0)
	check := func(delta int64, key string, wantStars, wantNano int64) {
		a, b, e := store.ExchangeGram(ctx, user.ID, delta, key)
		if e != nil {
			t.Fatal(e)
		}
		balance, e := stars.GetBalance(ctx, user.ID)
		if e != nil || balance.Balance != a || a != wantStars || b != wantNano || walletGramBalance(t, ctx, pool, user.ID) != b {
			t.Fatalf("stars %d nano %d: %v", a, b, e)
		}
	}
	check(100, "exchange-test-0001", 600, 0)
	check(100, "exchange-test-0001", 600, 0)
	if _, _, e := store.ExchangeGram(ctx, user.ID, 1, "exchange-test-0002"); e == nil {
		t.Fatal("overdraft")
	}
	check(-100, "exchange-test-0003", 500, 1000000000)
}

func TestFlyWinterGroup(t *testing.T) {
	ctx := context.Background()
	p := testPool(t)
	if _, e := p.Exec(ctx, WinterDDL); e != nil {
		t.Fatal(e)
	}
	u := NewUserStore(p)
	c := NewChannelStore(p)
	now := int(time.Now().Unix())
	ids := []int64{}
	for i := 0; i < 4; i++ {
		a := createTestUser(t, ctx, u, "+1887"+randomSuffix(t)+"01", "Winter", "")
		ids = append(ids, a.ID)
	}
	g, e := c.CreateChannel(ctx, domain.CreateChannelRequest{CreatorUserID: ids[0], Title: "Santa", Megagroup: true, Date: now})
	if e != nil {
		t.Fatal(e)
	}
	for _, id := range ids[1:3] {
		if _, e = c.JoinChannel(ctx, g.Channel.ID, id, now); e != nil {
			t.Fatal(e)
		}
	}
	event := ""
	call := func(i int, op string, allow bool) flyRow {
		t.Helper()
		tx, e := p.Begin(ctx)
		if e != nil {
			t.Fatal(e)
		}
		defer tx.Rollback(ctx)
		v, e := FlyWinter(ctx, tx, ids[i], op, fmt.Sprintf(`{"Room":"%d","Event":"%s","Budget":50}`, g.Channel.ID, event), 0, [8]byte{}, 0, [32]byte{}, true)
		if (e == nil) != allow {
			t.Fatalf("%s: %v", op, e)
		}
		if e == nil {
			if e = tx.Commit(ctx); e != nil {
				t.Fatal(e)
			}
		}
		return v
	}
	call(1, "start", false)
	event = call(0, "start", true)["id"].(string)
	call(3, "join", false)
	call(0, "join", true)
	call(1, "join", true)
	call(0, "draw", false)
	call(2, "join", true)
	call(1, "draw", false)
	call(0, "draw", true)
	call(0, "draw", false)
	seen := map[string]bool{}
	for i := 0; i < 3; i++ {
		v := call(i, "event", true)
		dest := v["recipient"].(string)
		if dest == winterNum(ids[i]) || seen[dest] {
			t.Fatal("invalid assignment")
		}
		seen[dest] = true
	}
	call(3, "event", false)
	call(0, "close", true)
}
