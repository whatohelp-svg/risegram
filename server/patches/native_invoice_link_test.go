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

func TestFlyInvoiceBillion(t *testing.T) {
	t.Setenv("TELESRV_WALLET_STATE_DIR", t.TempDir())
	c := newInvoiceChain(t)
	ctx := WithUserID(context.Background(), c.buyerID)
	const max = 1_000_000_000
	for _, amount := range []int64{0, -1, max + 1, 2_500_000_000} {
		if _, err := c.router.BotAPISendInvoice(ctx,c.botID,c.buyerID,"MRKT","Stars","reject",amount); err == nil {
			t.Fatalf("sendInvoice accepted %d", amount)
		}
		if _, err := c.router.FlyCreateInvoiceLink(ctx,c.botID,"MRKT","Stars","reject",amount); err == nil {
			t.Fatalf("createInvoiceLink accepted %d", amount)
		}
	}
	if _, err := c.router.BotAPISendInvoice(ctx,c.botID,c.buyerID,"MRKT","Stars","chat",max); err != nil {
		t.Fatal(err)
	}
	msg := &tg.InputInvoiceMessage{Peer:&tg.InputPeerUser{UserID:c.botID,AccessHash:1},MsgID:c.buyerInvoiceID(t)}
	url, err := c.router.FlyCreateInvoiceLink(ctx,c.botID,"MRKT","Stars","link",max)
	if err != nil { t.Fatal(err) }
	slug := &tg.InputInvoiceSlug{Slug: strings.TrimPrefix(url,"https://t.me/$")}
	for _, inv := range []tg.InputInvoiceClass{msg, slug} {
		form := c.dispatch(t,c.buyerID,&tg.PaymentsGetPaymentFormRequest{Invoice:inv}).(*tg.PaymentsPaymentFormStars)
		if form.Invoice.Currency != "XTR" || form.Invoice.Prices[0].Amount != max { t.Fatal("wrong amount") }
		initial := c.payerBalance(t)
		wallet := c.walletBalance(t)
		if _,err := c.stars.Credit(ctx,c.buyerID,max,domain.StarsReasonTopup,domain.Peer{},"fixture",""); err != nil { t.Fatal(err) }
		go c.answerNext(c.botID, domain.BotPreCheckoutAnswer{OK:true})
		for i:=0;i<2;i++ {
			c.dispatch(t,c.buyerID,&tg.PaymentsSendStarsFormRequest{FormID:form.FormID,Invoice:inv})
			if c.payerBalance(t)!=initial || c.walletBalance(t)!=wallet+max { t.Fatal("wrong charge or replay") }
		}
	}
}
