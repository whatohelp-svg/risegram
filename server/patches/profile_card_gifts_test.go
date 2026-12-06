package rpc

import (
	"context"
	"os"
	"testing"

	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/domain"
)

type cardGiftFixture struct {
	GiftsService
	gift domain.UniqueStarGift
}

func (f *cardGiftFixture) UniqueBySlug(_ context.Context, slug string) (domain.UniqueStarGift, bool, error) {
	return f.gift, f.gift.Slug == slug, nil
}

func TestRiseGramProfileCardRoundTrip(t *testing.T) {
	ctx := context.Background()
	dsn := os.Getenv("RISEGRAM_CARD_TEST_DATABASE")
	if dsn == "" {
		t.Skip("requires isolated PostgreSQL")
	}
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	sql, err := os.ReadFile("../../deploy/migrations/20261206010000_wallet_card_layout.up.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, string(sql)); err != nil {
		t.Fatal(err)
	}
	original := rgGiftValuePool
	rgGiftValuePool = pool
	defer func() { rgGiftValuePool = original }()
	const uid int64 = 101
	fixture := &cardGiftFixture{gift: domain.UniqueStarGift{ID: 28, Slug: "Cap-28", Owner: domain.Peer{Type: domain.PeerTypeUser, ID: uid}}}
	r := &Router{deps: Deps{Gifts: fixture}}
	key := cardGiftPrefix + fixture.gift.Slug
	pos := tg.MediaAreaCoordinates{X: 42, Y: 20, W: 13, H: 24, Rotation: 35}
	req := &tg.WalletSetCardStickersRequest{Stickers: []tg.InputWalletCardSticker{{NftAddress: key, Coordinates: pos}}, BgNftAddress: key}
	base := tg.WalletCard{Address: "test-wallet", Balance: 123}
	if _, err = r.saveRiseGramCard(ctx, uid, req, base); err != nil {
		t.Fatal(err)
	}
	view := base
	if err = r.readRiseGramCard(ctx, uid, &view); err != nil {
		t.Fatal(err)
	}
	if len(view.Stickers) != 1 || view.Stickers[0].Coordinates != pos || view.Stickers[0].Nft.Address != key || view.BgNftItem.Address != key || view.Balance != base.Balance {
		t.Fatalf("wrong profile layout: %+v", view)
	}
	if _, err = r.saveRiseGramCard(ctx, uid+1, req, base); err == nil {
		t.Fatal("accepted another user's gift")
	}
	fixture.gift.Owner.ID = uid + 1
	view = base
	if err = r.readRiseGramCard(ctx, uid, &view); err != nil || len(view.Stickers) != 0 || view.BgNftItem.Address != "" {
		t.Fatal("transferred gift remained on card", err)
	}
	if _, err = r.saveRiseGramCard(ctx, uid, &tg.WalletSetCardStickersRequest{}, base); err != nil {
		t.Fatal(err)
	}
	fixture.gift.Owner.ID = uid
	view = base
	if err = r.readRiseGramCard(ctx, uid, &view); err != nil || len(view.Stickers) != 0 {
		t.Fatal("removed sticker restored", err)
	}
}
