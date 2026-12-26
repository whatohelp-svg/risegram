package rpc

import (
    "context"
    "testing"
    "telesrv/internal/domain"
)

type flyProfileWallet struct {WalletService}
func (flyProfileWallet) State(context.Context, int64)(domain.WalletLink,int64,bool,error){
    return domain.WalletLink{Address:"public-test-address"},42000000000,true,nil
}
func TestFlyNoStickerProfile(t *testing.T) {
    t.Setenv("TELESRV_WALLET_STATE_DIR",t.TempDir())
    r:=&Router{}
    r.deps.Wallet=flyProfileWallet{}
    for viewer,want:=range map[int64]int64{5:42000000000,6:-1}{
        c,ok:=r.rgProfileCard(context.Background(),viewer,5)
        if !ok || c.Balance!=want || c.Address!="public-test-address"{t.Fatalf("card %d %v %+v",viewer,ok,c)}
    }
}
