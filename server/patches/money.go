package rpc

import (
	"context"
	"encoding/json"
	"github.com/iamxvbaba/td/tg"
	"os"
	"path/filepath"
	"strconv"
 "strings"
	"telesrv/internal/domain"
)

func rgNFT(g domain.UniqueStarGift, address string) tg.WalletNftItem {
	n := tg.WalletNftItem{Address: g.Slug, OwnerAddress: address, Index: strconv.Itoa(g.Num)}
	n.SetName(g.Title)
	n.SetGift(tgUniqueStarGift(g))
	return n
}

func (r *Router) rgInventory(ctx context.Context, uid int64, req *tg.WalletGetNftsRequest) (any, error) {
	if r.deps.Gifts == nil || req.Limit < 1 || req.Limit > 100 || len(req.Offset) > domain.MaxStarGiftsOffsetBytes {
		return nil, inputRequestInvalidErr()
	}
	link, _, ok, err := r.deps.Wallet.State(ctx, uid)
	if err != nil || !ok {
		return nil, internalErr()
	}
	owner := domain.Peer{Type: domain.PeerTypeUser, ID: uid}
	// A page can consist entirely of hidden gifts that were never added
    // to Money. Skip empty pages without losing the upstream cursor.
    ids := make([]int64, 0, req.Limit)
    offset := req.Offset
    for pages := 0; pages < 8; pages++ {
        p, err := r.deps.Gifts.ListSavedFiltered(ctx, domain.SavedStarGiftFilter{Owner: owner, ExcludeHosted: true, ExcludeUnlimited: true, Offset: offset, Limit: req.Limit})
        if err != nil { return nil, internalErr() }
        for _, g := range p.Gifts {
            if g.UniqueGiftID > 0 && flyInWallet(link,g) {ids = append(ids,g.UniqueGiftID)}
        }
        if p.NextOffset == offset {offset="";break}
        offset=p.NextOffset
        if len(ids)>0 || offset=="" {break}
    }
    out := &tg.WalletNftItems{NextOffset:offset}
    if len(ids) == 0 {
		return out, nil
	}
	gifts, err := r.deps.Gifts.UniqueByIDs(ctx, ids)
	if err != nil {
		return nil, internalErr()
	}
	for _, id := range ids {
		if g, ok := gifts[id]; ok && !g.Burned && g.Owner == owner {
			out.Items = append(out.Items, rgNFT(g, link.Address))
		}
	}
	return out, nil
}

// Persist layout only. Resolve every sticker against current ownership and visibility.
type rgLayout struct {
	Items      []tg.InputWalletCardSticker
	Background string
 HideBalance bool
 PublishBalance bool
}

func rgPath(uid int64) string {
	return filepath.Join(os.Getenv("TELESRV_WALLET_STATE_DIR"), "cards", strconv.FormatInt(uid, 10)+".json")
}
func rgValid(c tg.MediaAreaCoordinates) bool {
	return c.X >= 0 && c.X <= 100 && c.Y >= 0 && c.Y <= 100 && c.W > 0 && c.W <= 100 && c.H > 0 && c.H <= 100 && c.Rotation >= 0 && c.Rotation <= 360 && c.Flags == 0
}
func (r *Router) rgDecorate(ctx context.Context, uid int64, card *tg.WalletCard, l rgLayout) error {
	if r.deps.Gifts == nil || len(l.Items) > 10 {
		return inputRequestInvalidErr()
	}
	owner := domain.Peer{Type: domain.PeerTypeUser, ID: uid}
	seen := map[string]bool{}
	var stickers []tg.WalletCardSticker
	for _, s := range l.Items {
		slug := s.NftAddress
		ref := domain.SavedStarGiftRef{Owner: owner, Slug: slug}
		if seen[slug] || !ref.Valid() || !rgValid(s.Coordinates) {
			return inputRequestInvalidErr()
		}
		seen[slug] = true
		saved, ok, err := r.deps.Gifts.GetSaved(ctx, ref)
		if err != nil {
			return internalErr()
		}
		if !ok || saved.Unsaved || !saved.LifecycleStatus.Live() || saved.UniqueGiftID == 0 {
			continue
		}
		g, ok, err := r.deps.Gifts.UniqueByID(ctx, saved.UniqueGiftID)
		if err != nil {
			return internalErr()
		}
		if !ok || g.Burned || g.Owner != owner || g.Slug != slug {
			continue
		}
		nft := rgNFT(g, card.Address)
		stickers = append(stickers, tg.WalletCardSticker{Coordinates: s.Coordinates, Nft: nft})
		if slug == l.Background {
			card.SetBgNftItem(nft)
		}
	}
	if len(stickers) > 0 {
		card.SetStickers(stickers)
	}
	return nil
}
func (r *Router) rgProfileCard(ctx context.Context, viewer, uid int64) (tg.WalletCard, bool) {
	if viewer <= 0 || uid <= 0 { return tg.WalletCard{}, false }
	card, ok := r.widgetWalletCard(ctx, uid)
	if !ok { return tg.WalletCard{}, false }
	var l rgLayout
	data, err := os.ReadFile(rgPath(uid))
	// A public card needs no NFT. Never publish a balance by default or
	// on a corrupt / legacy layout or when its stickers are no longer owned.
	valid := err == nil && json.Unmarshal(data, &l) == nil
	if valid && len(l.Items) > 0 {
		if r.rgDecorate(ctx,uid,&card,l) != nil { return tg.WalletCard{},false }
	}
	if viewer != uid && (!valid || !l.PublishBalance || l.HideBalance) {
		card.Balance = -1
	}
	return card, true
}
func (r *Router) rgSaveCard(ctx context.Context, req *tg.WalletSetCardStickersRequest) (any, error) {
	uid, _, err := r.walletCaller(ctx, "card", 20)
	if err != nil {
		return nil, err
	}
	card, ok := r.widgetWalletCard(ctx, uid)
	if !ok || os.Getenv("TELESRV_WALLET_STATE_DIR") == "" {
		return nil, internalErr()
	}
	// Reserve a prefix outside the gift slug alphabet. Old clients cannot
    // inadvertently turn off privacy by rearranging stickers.
    bg := req.BgNftAddress
    hidden := !strings.HasPrefix(bg,"public:")
    if hidden { bg = strings.TrimPrefix(bg,"private:") } else { bg = strings.TrimPrefix(bg,"public:") }
    l := rgLayout{Items:req.Stickers, Background:bg, HideBalance:hidden, PublishBalance:!hidden}
	if err := r.rgDecorate(ctx, uid, &card, l); err != nil {
		return nil, err
	}
	if len(card.Stickers) != len(l.Items) || l.Background != "" && card.BgNftItem.Address == "" {
		return nil, inputRequestInvalidErr()
	}
	path := rgPath(uid)
	dir := filepath.Dir(path)
	if os.MkdirAll(dir, 0700) != nil {
		return nil, internalErr()
	}
	f, err := os.CreateTemp(dir, ".layout-")
	if err != nil {
		return nil, internalErr()
	}
	defer os.Remove(f.Name())
	err = json.NewEncoder(f).Encode(l)
	if err == nil {
		err = f.Sync()
	}
	if f.Close() != nil || err != nil || os.Rename(f.Name(), path) != nil {
		return nil, internalErr()
	}

 return &card, nil
}
