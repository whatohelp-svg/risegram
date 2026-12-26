package botapi

import (
    "context"
    "net/http"
    "strings"
    "telesrv/internal/domain"
)

type flyLinkIssuer interface {
    FlyCreateInvoiceLink(context.Context,int64,string,string,string,int64)(string,error)
}

func (h *handler) flyInvoiceLink(w http.ResponseWriter, r *http.Request, botID int64) {
    issuer,ok:=h.invoices.(flyLinkIssuer)
    if !ok {writeAPIError(w,503,"INVOICE_UNAVAILABLE");return}
    v,err:=requestValues(r)
    if err!=nil {writeAPIError(w,400,"BAD_REQUEST");return}
    if strings.TrimSpace(v["currency"])!=domain.PremiumCurrencyStars || v["provider_token"]!="" {
        writeAPIError(w,400,"CURRENCY_INVALID");return
    }
    if v["subscription_period"]!="" && v["subscription_period"]!="0" {
        writeAPIError(w,400,"SUBSCRIPTION_PERIOD_INVALID");return
    }
    amount,err:=invoiceAmount("",v["prices"])
    if err!=nil {writeAPIError(w,400,"INVOICE_AMOUNT_INVALID");return}
    url,err:=issuer.FlyCreateInvoiceLink(r.Context(),botID,v["title"],v["description"],v["payload"],amount)
    if err!=nil {writeAPIError(w,400,apiErrorDescription(err));return}
    writeAPIOK(w,url)
}
