package postgres

import (
    "context"
    "fmt"
    "testing"
    "time"

    "telesrv/internal/domain"
)

func TestFlySelfGiftBatch(t *testing.T) {
    pool:=testPool(t)
    ctx:=context.Background()
    suffix:=randomSuffix(t)
    now:=int(time.Now().Unix())
    u:=createTestUser(t,ctx,NewUserStore(pool),"+1881"+suffix+"05","SelfGift","")
    peer:=domain.Peer{Type:domain.PeerTypeUser,ID:u.ID}
    stars:=NewStarsStore(pool)
    if _,_,err:=stars.EnsureGrant(ctx,u.ID,30000,now);err!=nil {t.Fatal(err)}
    gifts:=NewStarGiftStore(pool)
    doc:=time.Now().UnixNano() & 0x7ffffffffffff000
    entry,err:=gifts.CreateCatalogRevision(ctx,domain.StarGiftCatalogWrite{
        Title:"Batch "+suffix,Stars:1200,ConvertStars:20,Enabled:true,
        Limited:true,AvailabilityTotal:25,AvailabilityRemains:25,
        Document:collectibleTestDocument(doc,"lifecycle.tgs"),
        Blob:collectibleTestBlob(doc,"lifecycle"),Animation:collectibleTestAnimation("lifecycle.tgs"),
        Actor:"integration",CommandID:"batch-"+suffix,
    })
    if err!=nil {t.Fatal(err)}
    lifecycle:=NewStarGiftLifecycleStore(pool,NewMessageStore(pool),0)
    var orders []*flyGiftOrder
    for i:=0;i<26;i++ {
        req:=issueLifecyclePurchaseForm(t,ctx,lifecycle,domain.StarGiftPurchaseRequest{
            BuyerUserID:u.ID,To:peer,GiftID:entry.Gift.ID,CommandKey:fmt.Sprintf("self-%s-%d",suffix,i),Date:now,HideName:true,
        })
        orders=append(orders,&flyGiftOrder{ctx:ctx,req:req})
    }
    check:=func(n int){
        t.Helper()
        bal,err:=stars.GetBalance(ctx,u.ID)
        if err!=nil || bal.Balance!=int64(30000-n*1200){t.Fatalf("balance %v %v",bal,err)}
        var stock,commands,ledger,saved int
        var sold bool
        err=pool.QueryRow(ctx,`SELECT c.availability_remains,r.sold_out,
          (SELECT count(*) FROM star_gift_purchase_commands WHERE buyer_user_id=$1),
          (SELECT count(*) FROM stars_transactions WHERE user_id=$1 AND amount=-1200),
          (SELECT count(DISTINCT msg_id) FROM peer_star_gifts WHERE gift_id=$2)
          FROM star_gift_catalog c JOIN star_gift_catalog_revisions r ON c.active_revision_id=r.id WHERE c.gift_id=$2`,u.ID,entry.Gift.ID).Scan(&stock,&sold,&commands,&ledger,&saved)
        if err!=nil || stock!=25-n || sold!=(n==25) || commands!=n || ledger!=n || saved!=n {
            t.Fatalf("n=%d stock=%d sold=%t commands=%d ledger=%d messages=%d err=%v",n,stock,sold,commands,ledger,saved,err)
        }
    }
    // Fail the second debit after a valid first one. Neither can leak out.
    if _,err:=pool.Exec(ctx,"UPDATE stars_balances SET balance=1200 WHERE user_id=$1",u.ID);err!=nil{t.Fatal(err)}
    if ok,err:=lifecycle.flyCommitSelf(ctx,orders[:2]);ok||err!=nil {t.Fatalf("overdraft: %v %v",ok,err)}
    if b,err:=stars.GetBalance(ctx,u.ID);err!=nil || b.Balance!=1200 {t.Fatalf("partial debit: %v %v",b,err)}
    if _,err:=pool.Exec(ctx,"UPDATE stars_balances SET balance=30000 WHERE user_id=$1",u.ID);err!=nil{t.Fatal(err)}
    check(0)
    for i:=0;i<18;i+=6 {
        ok,err:=lifecycle.flyCommitSelf(ctx,orders[i:i+6])
        if !ok || err!=nil {t.Fatalf("pipeline at %d: %v first=%v last=%v",i,err,orders[i].err,orders[i+5].err)}
        for j:=i;j<i+6;j++ {
            got:=orders[j].result
            if got.Balance.Balance!=int64(30000-(j+1)*1200) || got.Saved.MsgID<=0 || got.Send.SenderMessage.ID!=got.Saved.MsgID {t.Fatalf("receipt %d",j)}
        }
        check(i+6)
    }
    // The public entry point handles concurrent submissions and a duplicate.
    done:=make(chan error,7)
    for _,o:=range append(orders[18:24:24],orders[18]) {
        go func(){
            _,err:=lifecycle.PurchaseStarGift(ctx,o.req)
            done<-err
        }()
    }
    for range 7 {if err:=<-done;err!=nil{t.Fatal(err)}}
    check(24)
    if ok,err:=lifecycle.flyCommitSelf(ctx,orders[24:]);ok||err!=nil {t.Fatalf("oversell: %v %v",ok,err)}
    check(24)
    if _,err:=lifecycle.PurchaseStarGift(ctx,orders[24].req);err!=nil{t.Fatal(err)}
    if _,err:=lifecycle.PurchaseStarGift(ctx,orders[25].req);err==nil{t.Fatal("oversold")}
    got,err:=lifecycle.PurchaseStarGift(ctx,orders[0].req)
    if err!=nil || !got.Duplicate || got.Saved.ID!=orders[0].result.Saved.ID {t.Fatalf("replay: %v %v",got.Duplicate,err)}
    check(25)
}
