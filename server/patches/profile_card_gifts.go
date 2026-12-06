package rpc

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"strconv"
	"strings"

	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5"
	"telesrv/internal/domain"
)

const cardGiftPrefix = "risegram:gift:"

type cardDecoration struct {
	Stickers   []tg.InputWalletCardSticker
	Background string
}

func ownedCardGift(g domain.UniqueStarGift, uid int64) bool {
	return !g.Burned && g.Owner.Type == domain.PeerTypeUser && g.Owner.ID == uid
}

func cardNFT(g domain.UniqueStarGift, owner string) tg.WalletNftItem {
	item := tg.WalletNftItem{Address: cardGiftPrefix + g.Slug, OwnerAddress: owner, Index: strconv.FormatInt(g.ID, 10)}
	item.SetName(g.Title)
	item.SetGift(tgUniqueStarGift(g))
	return item
}

func (r *Router) riseGramNfts(ctx context.Context, uid int64, offset string, limit int) (any, error) {
	if r.deps.Gifts == nil || len(offset) > domain.MaxStarGiftsOffsetBytes {
		return nil, inputRequestInvalidErr()
	}
	if limit == 0 {
		limit = 20
	}
	page, err := r.deps.Gifts.ListSavedFiltered(ctx, domain.SavedStarGiftFilter{
		Owner: domain.Peer{Type: domain.PeerTypeUser, ID: uid}, ExcludeUnlimited: true, ExcludeUnupgradable: true, ExcludeUpgradable: true, ExcludeHosted: true, Offset: offset, Limit: limit,
	})
	if err != nil {
		return nil, err
	}
	link, _, _, err := r.deps.Wallet.State(ctx, uid)
	if err != nil {
		return nil, walletRPCError(err)
	}
	out := &tg.WalletNftItems{}
	for _, entry := range page.Gifts {
		if entry.Unique != nil && ownedCardGift(*entry.Unique, uid) {
			out.Items = append(out.Items, cardNFT(*entry.Unique, link.Address))
		}
	}
	if page.NextOffset != "" {
		out.SetNextOffset(page.NextOffset)
	}
	return out, nil
}

func validCardPosition(c tg.MediaAreaCoordinates) bool {
	within := func(n, lo, hi float64) bool { return !math.IsNaN(n) && n >= lo && n <= hi }
	return within(c.X, -50, 150) && within(c.Y, -50, 150) && within(c.W, 0.01, 200) && within(c.H, 0.01, 200) && within(c.Rotation, -360, 360) && within(c.Radius, 0, 100)
}

// Resolve ownership again when displaying a card so a transferred or burned gift disappears.
func (r *Router) decorateRiseGramCard(ctx context.Context, uid int64, card *tg.WalletCard, d cardDecoration, strict bool) error {
	seen := make(map[string]bool, len(d.Stickers))
	items := make([]tg.WalletCardSticker, 0, len(d.Stickers))
	for _, s := range d.Stickers {
		key := s.NftAddress
		if !strings.HasPrefix(key, cardGiftPrefix) || len(key) > 256 || seen[key] || !validCardPosition(s.Coordinates) {
			return inputRequestInvalidErr()
		}
		seen[key] = true
		gift, ok, err := r.deps.Gifts.UniqueBySlug(ctx, strings.TrimPrefix(key, cardGiftPrefix))
		if err != nil {
			return err
		}
		if !ok || !ownedCardGift(gift, uid) {
			if strict {
				return inputRequestInvalidErr()
			}
			continue
		}
		nft := cardNFT(gift, card.Address)
		items = append(items, tg.WalletCardSticker{Coordinates: s.Coordinates, Nft: nft})
		if key == d.Background {
			card.SetBgNftItem(nft)
		}
	}
	if d.Background != "" && !seen[d.Background] {
		return inputRequestInvalidErr()
	}
	if len(items) > 0 {
		card.SetStickers(items)
	}
	return nil
}

func (r *Router) saveRiseGramCard(ctx context.Context, uid int64, req *tg.WalletSetCardStickersRequest, card tg.WalletCard) (any, error) {
	if rgGiftValuePool == nil || r.deps.Gifts == nil {
		return nil, internalErr()
	}
	d := cardDecoration{Stickers: req.Stickers, Background: req.BgNftAddress}
	if err := r.decorateRiseGramCard(ctx, uid, &card, d, true); err != nil {
		return nil, err
	}
	payload, err := json.Marshal(d)
	if err != nil {
		return nil, inputRequestInvalidErr()
	}
	_, err = rgGiftValuePool.Exec(ctx, `INSERT INTO risegram_wallet_card_layouts(user_id,layout) VALUES ($1,$2::jsonb) ON CONFLICT(user_id) DO UPDATE SET layout=excluded.layout`, uid, string(payload))
	if err != nil {
		return nil, internalErr()
	}
	return &card, nil
}

func (r *Router) readRiseGramCard(ctx context.Context, uid int64, card *tg.WalletCard) error {
	if rgGiftValuePool == nil || r.deps.Gifts == nil {
		return nil
	}
	var payload []byte
	err := rgGiftValuePool.QueryRow(ctx, "SELECT layout FROM risegram_wallet_card_layouts WHERE user_id=$1", uid).Scan(&payload)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	var d cardDecoration
	if err = json.Unmarshal(payload, &d); err != nil {
		return err
	}
	return r.decorateRiseGramCard(ctx, uid, card, d, false)
}
