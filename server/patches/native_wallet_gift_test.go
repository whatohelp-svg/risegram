package rpc

import (
    "context"
    "os"
    "testing"
    "time"
    "github.com/iamxvbaba/td/tg"
    "github.com/iamxvbaba/td/tlprofile"
    "telesrv/internal/domain"
)

type flyWalletTestGifts struct {
    *withdrawalRPCGifts
    saved domain.SavedStarGift
    hides int
}
func (s *flyWalletTestGifts) GetSaved(context.Context, domain.SavedStarGiftRef)(domain.SavedStarGift,bool,error) {
    return s.saved,true,nil
}
func (s *flyWalletTestGifts) UniqueByID(context.Context,int64)(domain.UniqueStarGift,bool,error) {
    return s.uniques["withdrawal-test-gift"],true,nil
}
func (s *flyWalletTestGifts) ToggleSaved(_ context.Context,ref domain.SavedStarGiftRef, hide bool)(bool,error) {
    if !hide || ref.Owner != s.saved.Owner {return false,nil}
    s.hides++
    s.saved.Unsaved=true
    return true,nil
}
func TestFlyWalletMove(t *testing.T) {
    t.Setenv("TELESRV_WALLET_STATE_DIR",t.TempDir())
    r,uid,base,account,auth,key := starGiftWithdrawalRouter(t)
    ctx := WithAuthKeyID(WithUserID(context.Background(),uid),key)
    link := domain.WalletLink{UserID:uid, Address:"test-wallet"}
    r.deps.Wallet=&walletRPCFixture{links:[]domain.WalletLink{link}}
    gifts := &flyWalletTestGifts{withdrawalRPCGifts:base,saved:domain.SavedStarGift{ID:15,Owner:domain.Peer{Type:domain.PeerTypeUser,ID:uid}, UniqueGiftID:72,LifecycleStatus:domain.StarGiftLifecycleActive}}
    r.deps.Gifts=gifts
    path := flyGiftPath(uid,gifts.saved)
    req := &tg.PaymentsWithdrawStarGiftRequest{Stargift:&tg.InputSavedStarGiftSlug{Slug:"withdrawal-test-gift"},TmpPassword:[]byte("test")}
    wire:=encodeExactLayerRPC(t,tlprofile.Profile233,req)
    admitted,err:=r.AdmitLayer(tlprofile.Profile233,&wire,tlprofile.Limits{})
    if err!=nil || admitted.Call().WireID()!=0xec2030ae || !r.dispatcher.Has(admitted.Call().Method()) {
        t.Fatalf("Android wallet method not registered: %v",err)
    }
    reject := func(){
        t.Helper()
        if ok,err:=r.flyWithdrawGift(ctx,req); ok || err==nil {t.Fatal("unsafe move accepted")}
        if _,err:=os.Stat(path); !os.IsNotExist(err) || gifts.hides!=0 {t.Fatal("gift modified on rejection")}
    }
    account.checkErr=domain.ErrPasswordHashInvalid
    reject()
    account.checkErr=nil
    old:=auth.authorization.CreatedAt
    auth.authorization.CreatedAt=time.Now()
    reject()
    auth.authorization.CreatedAt=old
    req.Stargift=&tg.InputSavedStarGiftSlug{Slug:"owned-by-someone-else"}
    reject()
    req.Stargift=&tg.InputSavedStarGiftSlug{Slug:"withdrawal-test-gift"}
    gifts.saved.Converted=true
    reject()
    gifts.saved.Converted=false
    req.KeepOnProfile=true
    if ok,err:=r.flyWithdrawGift(ctx,req); !ok || err!=nil || gifts.hides!=0 {t.Fatalf("keep: %v",err)}
    if data,err:=os.ReadFile(path); err!=nil || string(data)!=link.Address {t.Fatal("missing receipt")}
    req.KeepOnProfile=false
    for i:=0;i<2;i++ {
        if ok,err:=r.flyWithdrawGift(ctx,req); !ok || err!=nil {t.Fatalf("hide: %v",err)}
    }
    if base.calls!=0 || gifts.hides!=1 || !flyInWallet(link,gifts.saved) {t.Fatal("duplicate, external export or hidden NFT missing")}
    link.Address="other"
    if flyInWallet(link,gifts.saved) {t.Fatal("wallet changed")}
}

func TestFlyMRKTInvoice50000(t *testing.T) {
    c:=newInvoiceChain(t)
    _,err:=c.router.BotAPISendInvoice(context.Background(),c.botID,c.buyerID,"MRKT","Пополнить баланс","test-mrkt",50000)
    if err!=nil {t.Fatal(err)}
    msgID:=c.buyerInvoiceID(t)
    got,found,err:=c.router.deps.Bots.BotInvoiceByMessage(context.Background(),c.botID,c.buyerID,msgID)
    if err!=nil || !found || got.Amount!=50000 || got.Currency!="XTR" || got.Paid {t.Fatalf("invoice %v %v",found,err)}
}

type flyWalletPages struct {
    *flyWalletTestGifts
    pages int
}
func (s *flyWalletPages) ListSavedFiltered(_ context.Context, f domain.SavedStarGiftFilter)(domain.SavedStarGiftPage,error) {
    s.pages++
    gift:=s.saved
    next:=""
    if f.Offset=="" {gift.ID++;gift.UniqueGiftID++;next="next"}
    return domain.SavedStarGiftPage{Gifts:[]domain.SavedStarGift{gift},NextOffset:next},nil
}
func (s *flyWalletPages) UniqueByIDs(_ context.Context, ids []int64)(map[int64]domain.UniqueStarGift,error){
    return map[int64]domain.UniqueStarGift{72:s.uniques["withdrawal-test-gift"]},nil
}
func TestFlyWalletHiddenPages(t *testing.T) {
    t.Setenv("TELESRV_WALLET_STATE_DIR",t.TempDir())
    r,uid,base,_,_,_ := starGiftWithdrawalRouter(t)
    link:=domain.WalletLink{UserID:uid, Address:"test-wallet"}
    r.deps.Wallet=&walletRPCFixture{links:[]domain.WalletLink{link}}
    saved:=domain.SavedStarGift{ID:15,Owner:domain.Peer{Type:domain.PeerTypeUser,ID:uid},UniqueGiftID:72,Unsaved:true,LifecycleStatus:domain.StarGiftLifecycleActive}
    gifts:=&flyWalletPages{flyWalletTestGifts:&flyWalletTestGifts{withdrawalRPCGifts:base,saved:saved}}
    r.deps.Gifts=gifts
    if err:=flyRememberGift(flyGiftPath(uid,saved),link.Address);err!=nil{t.Fatal(err)}
    resp,err:=r.rgInventory(context.Background(),uid,&tg.WalletGetNftsRequest{Limit:5})
    if err!=nil {t.Fatal(err)}
    out:=resp.(*tg.WalletNftItems)
    if gifts.pages!=2 || len(out.Items)!=1 || out.Items[0].Address!="withdrawal-test-gift" {t.Fatal("hidden page masked private wallet item")}
}
