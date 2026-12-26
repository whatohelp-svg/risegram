package rpc

import (
    "context"
    "os"
    "path/filepath"
    "strconv"
    "time"

    "github.com/iamxvbaba/td/tg"
    "github.com/iamxvbaba/td/tgerr"
    "telesrv/internal/domain"
)

// FlyGram Money is a local projection of owned collectibles, not a TON
// custodian. A receipt keeps the item in the private wallet when hidden.
// Never use receipts as ownership evidence or as permission to send a gift.
func flyGiftPath(uid int64, saved domain.SavedStarGift) string {
    dir := os.Getenv("TELESRV_WALLET_STATE_DIR")
    if dir == "" || uid <= 0 || saved.ID <= 0 || saved.UniqueGiftID <= 0 { return "" }
    return filepath.Join(dir,"collectibles",strconv.FormatInt(uid,10),
        strconv.FormatInt(saved.UniqueGiftID,10)+"-"+strconv.FormatInt(saved.ID,10))
}

func flyInWallet(link domain.WalletLink, saved domain.SavedStarGift) bool {
    if link.UserID <= 0 || link.Address == "" || saved.Owner != (domain.Peer{Type:domain.PeerTypeUser,ID:link.UserID}) {return false}
    if !saved.Unsaved {return true}
    data, err := os.ReadFile(flyGiftPath(link.UserID,saved))
    return err == nil && string(data) == link.Address
}

func flyRememberGift(path, address string) error {
    if path == "" || address == "" { return os.ErrInvalid }
    dir := filepath.Dir(path)
    if err := os.MkdirAll(dir,0700); err != nil {return err}
    f, err := os.CreateTemp(dir,".gift-")
    if err != nil {return err}
    defer os.Remove(f.Name())
    _, err = f.WriteString(address)
    if err == nil {err = f.Sync()}
    if closeErr := f.Close(); err == nil {err = closeErr}
    if err != nil {return err}
    return os.Rename(f.Name(),path)
}

func (r *Router) flyWithdrawGift(ctx context.Context, req *tg.PaymentsWithdrawStarGiftRequest) (bool,error) {
    if req == nil || req.Flags &^ 1 != 0 || req.Stargift == nil {return false,starGiftInvalidErr()}
    uid,_,err := r.walletCaller(ctx,"gift",12)
    if err != nil {return false,err}
    checked, err := r.checkedGiftWithdrawal(ctx,req.Stargift,func(id int64, key [8]byte, now time.Time) error {
        return r.deps.Account.CheckTmpPassword(ctx,id,key,req.TmpPassword,now)
    })
    if err != nil {return false,err}
    ref := checked.Ref
    link,_,ok,err := r.deps.Wallet.State(ctx,uid)
    if err != nil || !ok || link.Address == "" || link.UserID != uid || checked.UserID != uid {
        return false,tgerr.New(400,"WALLET_UNAVAILABLE")
    }
    saved,ok,err := r.deps.Gifts.GetSaved(ctx,ref)
    if err != nil || !ok || saved.Owner != ref.Owner || saved.UniqueGiftID <= 0 || saved.Converted ||
        saved.LifecycleStatus != domain.StarGiftLifecycleActive || saved.CanExportAt > checked.Date {
        return false,starGiftInvalidErr()
    }
    g,ok,err := r.deps.Gifts.UniqueByID(ctx,saved.UniqueGiftID)
    if err != nil || !ok || g.ID != saved.UniqueGiftID || g.Owner != ref.Owner || g.Burned ||
        g.OwnerAddress != "" || g.GiftAddress != "" || g.ResellAmount != nil ||
        g.Slug == "" || (ref.Slug != "" && ref.Slug != g.Slug) {
        return false,starGiftInvalidErr()
    }
    // Persist before hiding: a failed write must never remove a profile item.
    if err := flyRememberGift(flyGiftPath(uid,saved),link.Address); err != nil {
        return false,tgerr.New(400,"WALLET_UNAVAILABLE")
    }
    if !req.KeepOnProfile && !saved.Unsaved {
        // The store locks and checks the active row under this owner.
        updated,err := r.deps.Gifts.ToggleSaved(ctx,ref,true)
        if err != nil || !updated { return false,starGiftInvalidErr() }
        r.invalidateStarGiftOwnerProjection(ref.Owner)
    }
    return true,nil
}
