package rpc

import (
    "context"
    "crypto/rand"
    "crypto/sha256"
    "encoding/binary"
    "encoding/hex"
    "encoding/json"
    "errors"
    "fmt"
    "os"
    "path/filepath"
    "strings"
    "time"

    "github.com/iamxvbaba/td/tg"
    "github.com/iamxvbaba/td/tgerr"
    "telesrv/internal/domain"
)

// The opaque slug contains no amount, payload, bot token or account information.
// Price and recipient come exclusively from the server on both preview and pay.
type flyLink struct {
    BotID int64
    Title, Description, Payload string
    Amount int64
    Expires int64
}

func (l flyLink) valid() bool {
    i:=domain.Invoice{Title:l.Title,Description:l.Description,StartParam:l.Payload,AmountStars:l.Amount}
    return l.BotID>0 && i.Valid() && l.Payload!="" && domain.ValidBotInvoiceAmount(l.Amount)
}

func flyInvoicePath(slug string) string {
    dir:=os.Getenv("TELESRV_WALLET_STATE_DIR")
    if dir=="" || len(slug)!=48 {return ""}
    if _,err:=hex.DecodeString(slug);err!=nil || strings.ToLower(slug)!=slug {return ""}
    return filepath.Join(dir,"invoices",slug[:2],slug+".json")
}

func (r *Router) FlyCreateInvoiceLink(ctx context.Context, botID int64, title, description, payload string, amount int64)(string,error) {
    l:=flyLink{botID,strings.TrimSpace(title),strings.TrimSpace(description),payload,amount,r.clock.Now().Add(24*time.Hour).Unix()}
    if !l.valid() {return "",errors.New("INVOICE_INVALID")}
    if r.deps.Limiter!=nil {
        allowed,_,err:=r.deps.Limiter.AllowN(ctx,fmt.Sprintf("invoice-link:%d",botID),1,60,time.Minute)
        if err!=nil || !allowed {return "",errors.New("TOO_MANY_REQUESTS")}
    }
    var nonce [24]byte
    if _,err:=rand.Read(nonce[:]);err!=nil {return "",errors.New("INVOICE_UNAVAILABLE")}
    slug:=hex.EncodeToString(nonce[:])
    path:=flyInvoicePath(slug)
    if path=="" || os.MkdirAll(filepath.Dir(path),0700)!=nil {return "",errors.New("INVOICE_UNAVAILABLE")}
    f,err:=os.OpenFile(path,os.O_CREATE|os.O_EXCL|os.O_WRONLY,0600)
    if err!=nil {return "",errors.New("INVOICE_UNAVAILABLE")}
    err=json.NewEncoder(f).Encode(l)
    if err==nil {err=f.Sync()}
    if closeErr:=f.Close();err!=nil || closeErr!=nil {os.Remove(path);return "",errors.New("INVOICE_UNAVAILABLE")}
    // Sweep only our own shard occasionally. Invoice rows, payment
    // receipts and refunds live separately in PostgreSQL.
    if nonce[1] < 16 { flyCleanExpiredLinks(filepath.Dir(path),r.clock.Now()) }
    return "https://t.me/$"+slug,nil
}

func flyCleanExpiredLinks(dir string, now time.Time) {
    entries,err:=os.ReadDir(dir)
    if err!=nil {return}
    for _,e:=range entries {
        if !e.Type().IsRegular() || !strings.HasSuffix(e.Name(),".json") {continue}
        path:=flyInvoicePath(strings.TrimSuffix(e.Name(),".json"))
        if path=="" || filepath.Dir(path)!=dir {continue}
        if info,err:=e.Info();err==nil && info.ModTime().Before(now.Add(-25*time.Hour)) {
            _=os.Remove(path)
        }
    }
}

func (r *Router) flyReadInvoice(ctx context.Context, uid int64,slug string)(flyLink,int64,error) {
    var l flyLink
    invalid:=tgerr.New(400,"INVOICE_INVALID")
    if uid<=0 || r.deps.Users==nil || r.deps.Bots==nil {return l,0,invalid}
    bot,known,lookupErr:=r.lookupUserBotStatus(ctx,uid)
    if lookupErr!=nil || !known || bot {return l,0,invalid}
    data,err:=os.ReadFile(flyInvoicePath(slug))
    if err!=nil || json.Unmarshal(data,&l)!=nil || !l.valid() || l.Expires<=r.clock.Now().Unix() {return l,0,invalid}
    // A different payer or link cannot reuse this form. PostgreSQL also
    // deduplicates invoice issuance by the bot's stable private-message random_id.
    key:=sha256.Sum256([]byte(fmt.Sprintf("flygram-invoice:%d:%s",uid,slug)))
    id:=int64(binary.BigEndian.Uint64(key[:8])>>1)
    if id==0 {return l,0,invalid}
    return l,id,nil
}

func (r *Router) flyInvoiceForm(ctx context.Context,uid int64,slug string)(tg.PaymentsPaymentFormClass,error) {
    l,id,err:=r.flyReadInvoice(ctx,uid,slug)
    if err!=nil {return nil,err}
    bot,ok,err:=r.deps.Users.ByID(ctx,uid,l.BotID)
    if err!=nil || !ok || !bot.Bot || bot.Deleted {return nil,tgerr.New(400,"INVOICE_INVALID")}
    return &tg.PaymentsPaymentFormStars{FormID:id,BotID:l.BotID,Title:l.Title,Description:l.Description,
        Invoice:tg.Invoice{Currency:domain.PremiumCurrencyStars, Prices:[]tg.LabeledPrice{{Label:l.Title,Amount:l.Amount}}},
        Users:tgUsersForViewer(uid,[]domain.User{bot})},nil
}

func (r *Router) flyPayInvoice(ctx context.Context,uid int64,slug string,req *tg.PaymentsSendPaymentFormRequest)(tg.PaymentsPaymentResultClass,error) {
    l,id,err:=r.flyReadInvoice(ctx,uid,slug)
    if err!=nil {return nil,err}
    if req.FormID!=id || req.RequestedInfoID!="" || req.ShippingOptionID!="" || req.TipAmount!=0 || r.deps.Stars==nil {
        return nil,tgerr.New(400,"PAYMENT_FORM_INVALID")
    }
    msg,err:=r.flySendInvoice(ctx,l.BotID,uid,l.Title,l.Description,l.Payload,l.Amount,id,true)
    if err!=nil || msg.ID<=0 || msg.OwnerUserID!=uid {return nil,tgerr.New(400,"INVOICE_INVALID")}
    inv,ok,err:=r.deps.Bots.BotInvoiceByMessage(ctx,l.BotID,uid,msg.ID)
    if err!=nil || !ok || inv.BotUserID!=l.BotID || inv.ChatID!=uid || inv.Payload!=l.Payload || inv.Amount!=l.Amount ||
        inv.Currency!=domain.PremiumCurrencyStars || inv.Title!=l.Title || inv.Description!=l.Description {
        return nil,tgerr.New(400,"INVOICE_INVALID")
    }
    // Never settle against a client price. Reuse pre-checkout, atomic charge,
    // successful_payment, refund and replay handling from ordinary invoices.
    checked:=*req
    checked.FormID=botInvoiceFormID(inv)
    result,_,err:=r.flySettleStored(ctx,uid,&checked,inv)
    return result,err
}
