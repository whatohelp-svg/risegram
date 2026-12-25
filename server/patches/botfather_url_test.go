package bots

import (
    "context"
    "strings"
    "testing"

    "telesrv/internal/domain"
    "telesrv/internal/store/memory"
)

func TestFlyBotFatherWebApp(t *testing.T) {
    ctx := context.Background()
    svc, users, _, _ := newTestService(t)
    owner := newOwner(t, users, "+201801")
    other := newOwner(t, users, "+201802")
    bot := makeBot(t, svc, owner, "Market", "market_demo_bot")
    makeBot(t, svc, other, "Other", "other_demo_bot")
    reg := memory.NewCollectibleUsernameStore()
    users.AttachUsernameRegistry(reg)
    peer := domain.Peer{Type:domain.PeerTypeUser,ID:bot.ID}
    if _,_,err:=reg.MintCollectibleUsername(ctx,domain.MintCollectibleUsernameRequest{Username:"marketalias",Owner:peer});err!=nil{t.Fatal(err)}
    if _,err:=reg.SetUsernameActive(ctx,peer,"marketalias",true);err!=nil{t.Fatal(err)}
    for _, id := range []int64{other.ID,owner.ID} {
        svc.handleBotFather(ctx,id,"/newapp")
        svc.handleBotFather(ctx,id,"@marketalias")
        for _, bad := range []string{"http://example.org", "https://localhost", "https://user:secret@example.com", "https://example.com\n"+strings.Repeat("X",65)} {
            svc.handleBotFather(ctx,id,bad)
        }
        if _,found,_:=svc.GetMainBotApp(ctx,bot.ID);found{t.Fatal("invalid address saved")}
        reply:=svc.handleBotFather(ctx,id,"https://example.org/app\nMarket")
        app,found,err:=svc.GetMainBotApp(ctx,bot.ID)
        if id==other.ID {
            if found { t.Fatal("non-owner attached app") }
            continue
        }
        if err!=nil || !found || app.URL!="https://example.org/app" || !app.Main || app.Title!="Market" {
            t.Fatalf("missing app: %v %v %s",found,err,reply.Text)
        }
    }
    svc.handleBotFather(ctx,owner.ID,"/setmenubutton")
    svc.handleBotFather(ctx,owner.ID,"@market_demo_bot")
    svc.handleBotFather(ctx,owner.ID,"https://example.org/new")
    button, err:=svc.GetBotMenuButton(ctx,bot.ID)
    apps, listErr:=svc.ListBotApps(ctx,bot.ID)
    if err!=nil || listErr!=nil || len(apps)!=1 || button.URL!="https://example.org/new" || button.URL!=apps[0].URL || button.Text=="" {
        t.Fatalf("update failed: %v %v %+v",err,listErr,button)
    }
}
