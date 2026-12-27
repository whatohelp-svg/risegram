"""Wire XTR links to the same PostgreSQL checkout used by sendInvoice."""
from pathlib import Path

def replace(file, before, after):
    p = Path("internal") / file
    s = p.read_text()
    assert s.count(before) == 1, (file,before)
    p.write_text(s.replace(before,after))

replace("botapi/server.go",'case "sendinvoice":','''case "createinvoicelink":
        h.flyInvoiceLink(w,r,botID)
    case "sendinvoice":''')
replace("botapi/projection.go",'if payment := apiSuccessfulPayment(msg.Media); payment != nil {','''if msg.Media != nil && msg.Media.Kind == domain.MessageMediaKindInvoice && msg.Media.ProductInvoice != nil {
        inv:=msg.Media.ProductInvoice
        out["invoice"]=map[string]any{"title":inv.Title,"description":inv.Description,"start_parameter":inv.StartParam,"currency":domain.PremiumCurrencyStars,"total_amount":inv.AmountStars}
    }
    if payment := apiSuccessfulPayment(msg.Media); payment != nil {''')

# Apply the same whole-Star range to both Bot API input formats and direct
# RPC callers. Previously issued unpaid invoices also pass through this gate.
replace("botapi/invoice.go", "amount <= 0", "!domain.ValidBotInvoiceAmount(amount)")
replace("botapi/invoice.go", "prices[0].Amount <= 0", "!domain.ValidBotInvoiceAmount(prices[0].Amount)")
replace("rpc/bot_invoice.go", "if amount <= 0 {", "if !domain.ValidBotInvoiceAmount(amount) {")
replace("rpc/bot_invoice.go", "if invoice.Paid {", """if !invoice.Settled() && !domain.ValidBotInvoiceAmount(invoice.Amount) {
        return nil, tgerr.New(400, "INVOICE_AMOUNT_INVALID")
    }
    if invoice.Paid {""")

# Use the buyer's message id for payment, preserving the bot's own id in the API result.
p = Path('internal/rpc/bot_invoice.go')
s = p.read_text()
a = s.index('if r == nil',s.index('func (r *Router) BotAPISendInvoice('))
b = s.index('sent := result.SenderMessage',a)
assert s[a:b].count('RandomID: randomNonZeroInt64()') == 1
s = s[:a] + '''return r.flySendInvoice(ctx,botID,chatID,title,description,payload,amount,randomNonZeroInt64(),false)
}

func (r *Router) flySendInvoice(ctx context.Context,botID,chatID int64,title,description,payload string,amount,randomID int64,buyerCopy bool)(domain.Message,error) {
    ''' + s[a:b].replace('RandomID: randomNonZeroInt64()', 'RandomID: randomID') + '''if buyerCopy {return result.RecipientMessage,nil}
    ''' + s[b:]
p.write_text(s)
replace("rpc/bot_invoice_settle.go",'// A real XTR purchase carries neither shipping nor a tip: telesrv models no','''return r.flySettleStored(ctx,userID,req,invoice)
}

func (r *Router) flySettleStored(ctx context.Context,userID int64,req *tg.PaymentsSendPaymentFormRequest, invoice domain.BotInvoice)(tg.PaymentsPaymentResultClass,bool,error) {
    // Replays of historical settlements must keep their original receipt.
    if !invoice.Settled() && !domain.ValidBotInvoiceAmount(invoice.Amount) {
        return nil, true, tgerr.New(400, "INVOICE_AMOUNT_INVALID")
    }
    // A real XTR purchase carries neither shipping nor a tip: telesrv models no''')
replace("rpc/payments_star_gifts.go",'''case *tg.InputInvoiceMessage:
		// A bot's own invoice''','''case *tg.InputInvoiceSlug:
        return r.flyInvoiceForm(ctx,userID,inv.Slug)
    case *tg.InputInvoiceMessage:
        // A bot's own invoice''')
replace("rpc/payments_star_gifts.go",'if msgInv, ok := req.Invoice.(*tg.InputInvoiceMessage); ok {','''if slug, ok := req.Invoice.(*tg.InputInvoiceSlug); ok {
        return r.flyPayInvoice(ctx,userID,slug.Slug,&tg.PaymentsSendPaymentFormRequest{FormID:req.FormID,Invoice:slug})
    }
    if msgInv, ok := req.Invoice.(*tg.InputInvoiceMessage); ok {''')
replace("rpc/payments_star_gifts.go",'// A bot invoice is settled for real Stars, so it is handled before the','''if slug, ok := req.Invoice.(*tg.InputInvoiceSlug); ok {
        return r.flyPayInvoice(ctx,userID,slug.Slug,req)
    }
    // A bot invoice is settled for real Stars, so it is handled before the''')
