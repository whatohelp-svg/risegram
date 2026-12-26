package rpc

import (
    "context"
    "testing"
    "strings"
    "github.com/iamxvbaba/td/tg"
    "telesrv/internal/domain"
)
func TestFlyInvoiceLinkCheckout(t *testing.T) {
    t.Setenv("TELESRV_WALLET_STATE_DIR",t.TempDir())
    c:=newInvoiceChain(t)
    ctx:=WithUserID(context.Background(),c.buyerID)
    start:=c.payerBalance(t)
    wallet:=c.walletBalance(t)
    issue:=func(amount int64)*tg.InputInvoiceSlug{
        t.Helper()
        url,err:=c.router.FlyCreateInvoiceLink(ctx,c.botID,"MRKT","Пополнить баланс","order-test",amount)
        if err!=nil || !strings.HasPrefix(url,"https://t.me/$") {t.Fatalf("issue: %v",err)}
        return &tg.InputInvoiceSlug{Slug:strings.TrimPrefix(url,"https://t.me/$")}
    }
    large:=issue(50000)
    f:=c.dispatch(t,c.buyerID,&tg.PaymentsGetPaymentFormRequest{Invoice:large}).(*tg.PaymentsPaymentFormStars)
    if f.BotID!=c.botID || f.Invoice.Currency!="XTR" || f.Invoice.Prices[0].Amount!=50000 {t.Fatal("incorrect form")}
    if _,err:=c.router.flyInvoiceForm(ctx,c.buyerID,"../../secret");err==nil {t.Fatal("invalid slug")}
    link:=issue(100)
    if _,err:=c.router.onPaymentsSendStarsForm(ctx,&tg.PaymentsSendStarsFormRequest{Invoice:link,FormID:f.FormID});err==nil {t.Fatal("cross-form payment")}
    form:=c.dispatch(t,c.buyerID,&tg.PaymentsGetPaymentFormRequest{Invoice:link}).(*tg.PaymentsPaymentFormStars)
    if c.payerBalance(t)!=start || c.walletBalance(t)!=wallet {t.Fatal("preview moved funds")}
    go c.answerNext(c.botID,domain.BotPreCheckoutAnswer{OK:true})
    for i:=0;i<2;i++ {
        got:=c.dispatch(t,c.buyerID,&tg.PaymentsSendStarsFormRequest{FormID:form.FormID,Invoice:link})
        if _,ok:=got.(*tg.PaymentsPaymentResult);!ok {t.Fatalf("result %T",got)}
        if c.payerBalance(t)!=start-100 || c.walletBalance(t)!=wallet+100 {t.Fatal("incorrect charge")}
    }
}
