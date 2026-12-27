"""Patch only the pinned private gift hooks. Fail on upstream changes."""
from pathlib import Path

root = Path("internal/store/postgres")


def replace(src, old, new):
    if src.count(old) != 1:
        raise RuntimeError(f"unexpected upstream for {old!r}")
    return src.replace(old, new)


p = root / "star_gift_purchase.go"
src = p.read_text()
anchor = "fingerprint := starGiftPurchaseFingerprint(req)\n\tmessageReq :="
src = replace(src, anchor, """if !req.BuyerIsBot && !req.IncludeUpgrade && !req.RecipientBlocked &&
        req.To.Type == domain.PeerTypeUser && req.To.ID == req.BuyerUserID {
        return s.flySelfPurchase(ctx, req)
    }
    return s.flyBuyPrivate(ctx, req, nil)
}

func (s *StarGiftLifecycleStore) flyBuyPrivate(ctx context.Context,req domain.StarGiftPurchaseRequest,part *flyGiftTx)(domain.StarGiftPurchaseResult,error){
    """ + anchor)
src = replace(src, "hooks := privateSendTxHooks{", """hooks := privateSendTxHooks{
        giftPart: part, userLanesHeld: part!=nil, giftWrite:true,""")
src = replace(src, "sent, err := s.messages.sendPrivateTextWithHooks(ctx, messageReq, hooks)", """sent, err := s.messages.sendPrivateTextWithHooks(ctx, messageReq, hooks)
    if part==nil && err!=nil {flyGiftDBError("purchase",err)}
    if part!=nil && (err!=nil || sent.Duplicate) {
        return domain.StarGiftPurchaseResult{},domain.ErrStarGiftUnavailable
    }""")
start = src.index("return s.debitLifecycleAmount(ctx, tx, req.BuyerUserID,")
end = src.index("\n}", start)
src = src[:start] + 'return flyGiftDebit(ctx,tx,req.BuyerUserID,charge,req.To,req.Date,domain.StarsReasonGift,"Star gift")' + src[end:]
# Keep the same number of pipeline steps even for the very last gift.
start = src.index("if err := tx.QueryRow(ctx, `UPDATE star_gift_catalog SET availability_remains")
end = src.index("} else if _, err := tx.Exec", start)
src = src[:start] + """if err := tx.QueryRow(ctx, `WITH stock AS (
 UPDATE star_gift_catalog SET availability_remains=availability_remains-1,
 first_sale_date=CASE WHEN first_sale_date=0 THEN $2 ELSE first_sale_date END,last_sale_date=$2,updated_at=now()
 WHERE gift_id=$1 AND availability_remains>0 RETURNING availability_remains,active_revision_id
), exhausted AS (
 UPDATE star_gift_catalog_revisions r SET sold_out=true FROM stock
 WHERE stock.availability_remains=0 AND stock.active_revision_id=r.id AND r.limited AND NOT r.sold_out
)
SELECT availability_remains FROM stock`, gift.ID,req.Date).Scan(&remains);err!=nil{
            if errors.Is(err,pgx.ErrNoRows){return domain.StarGift{},domain.SavedStarGift{},domain.StarsBalance{},domain.ErrStarGiftUnavailable}
            return domain.StarGift{},domain.SavedStarGift{},domain.StarsBalance{},err
        }
    """ + src[end:]
# Use the exact stock returned by each UPDATE, including earlier orders in this batch.
start = src.index("} else if _, err := tx.Exec", src.index("WITH stock AS"))
src = src[:start]+"gift.AvailabilityRemains=remains+1\n    "+src[start:]
p.write_text(src)

p = root / "message_send.go"
src = p.read_text()
src = replace(src, "type privateSendTxHooks struct {", """type privateSendTxHooks struct {
    giftPart *flyGiftTx
    giftWrite bool""")
src = replace(src,"if !isMessageBoxDuplicateKey(err) || attempt > 0 {","""if hooks.giftPart!=nil {return domain.SendPrivateTextResult{},err}
        var dbErr *pgconn.PgError
        if hooks.giftWrite && attempt==0 && errors.As(err,&dbErr) && (dbErr.Code=="40P01" || dbErr.Code=="40001") && ctx.Err()==nil {
            time.Sleep(time.Millisecond)
            continue
        }
        if !isMessageBoxDuplicateKey(err) || attempt > 0 {""")
src = replace(src,"if !req.IdempotencyPreflighted {","if !req.IdempotencyPreflighted && !hooks.giftWrite {")
start = src.index("tx, err := beginner.Begin(ctx)",src.index("func (s *MessageStore) sendPrivateTextOnce"))
end = src.index("if hooks.before != nil || req.ReplyTo != nil",start)
src = src[:start]+"""var tx pgx.Tx
    committed := false
    if hooks.giftPart!=nil {
        tx=hooks.giftPart
    } else {
        tx,err=beginner.Begin(ctx)
        if err!=nil{return domain.SendPrivateTextResult{},fmt.Errorf("begin send message tx: %w",err)}
        defer func(){if !committed{_ = tx.Rollback(ctx)}}()
        users:=normalizedUserLaneIDs([]int64{req.SenderUserID,req.RecipientUserID})
        if err:=flyLockMessageUsers(ctx,tx,users,users);err!=nil{return domain.SendPrivateTextResult{},err}
    }
    qtx:=sqlcgen.New(tx)
    """+src[end:]
start=src.index("senderBoxID, err = s.boxIDs.NextBoxID",src.index("pm, err := qtx.CreatePrivateMessage"))
end=src.index("senderPts, err :=",start)
src=src[:start]+"""if hooks.giftPart!=nil {
        senderBoxID=hooks.giftPart.box
    } else {
        """+src[start:end]+"}\n    "+src[end:]
src=replace(src,'if err := tx.Commit(ctx); err != nil {\n\t\treturn domain.SendPrivateTextResult{}, fmt.Errorf("commit send message tx: %w", err)', '''if hooks.giftPart!=nil{return result,nil}
    if err := tx.Commit(ctx); err != nil {
        return domain.SendPrivateTextResult{}, fmt.Errorf("commit send message tx: %w", err)''')
# Queue dialog, event and dispatch writes. All three are Exec-only sqlc calls.
start=src.index("if err := qtx.UpsertOutboxDialog",src.index("func (s *MessageStore) sendPrivateTextOnce"))
end=src.index("receiptRecipientBoxID, receiptRecipientPts :=",start)
block=src[start:end].replace("qtx.Upsert","writes.Upsert").replace("appendNewMessageEvent(ctx, qtx,", "appendNewMessageEvent(ctx, writes,").replace("enqueueDispatch(ctx, qtx,", "enqueueDispatch(ctx, writes,")
src=src[:start]+"""writes:=qtx
    var queued *poolInserts
    if hooks.giftWrite && hooks.giftPart==nil {
        queued=&poolInserts{Tx:tx}
        writes=sqlcgen.New(queued)
    }
    """+block+"""if queued!=nil {
        if err:=queued.flush(ctx);err!=nil{return domain.SendPrivateTextResult{},fmt.Errorf("gift delivery: %w",err)}
    }
    """+src[end:]
p.write_text(src)

p=root/"star_gift_upgrade.go"
src=p.read_text()
anchor="var result domain.StarGiftUpgradeResult\n\thooks := privateSendTxHooks{"
src=replace(src,anchor,anchor+"giftWrite:true,")
start=src.index("sent, err := s.messages.sendPrivateTextWithHooks",src.index("func (s *StarGiftUpgradeStore) UpgradeStarGift"))
end=src.index("\n",start)
src=src[:end]+'\n    if err!=nil{flyGiftDBError("upgrade",err)}'+src[end:]
src=replace(src, """SELECT n FROM generate_series($2::int, $3::int) AS n
WHERE NOT EXISTS (SELECT 1 FROM reserved r WHERE r.num=n)""",""", candidates(n) AS (
    SELECT $2::int
    UNION ALL SELECT num+1 FROM reserved WHERE num >= $2 AND num < $3
)
SELECT n FROM candidates WHERE n <= $3 AND NOT EXISTS (SELECT 1 FROM reserved r WHERE r.num=n)""")
start=src.index("result := domain.StarsBalance{UserID: userID}",src.index("func debitStarGiftUpgrade"))
end=src.index("\n}",start)
src=src[:start]+"""if amount!=0 {
        return flyGiftDebit(ctx,tx,userID,amount,peer,date,domain.StarsReasonGiftUpgrade,"Star gift upgrade")
    }
    result:=domain.StarsBalance{UserID:userID}
    err:=tx.QueryRow(ctx,`SELECT balance, granted FROM stars_balances WHERE user_id=$1 FOR UPDATE`,userID).Scan(&result.Balance,&result.Granted)
    if errors.Is(err,pgx.ErrNoRows){return result,nil}
    return result,err"""+src[end:]
start=src.index("var uniqueID int64",src.index("func (s *StarGiftUpgradeStore) UpgradeStarGift"))
end=src.index("var title string",start)
src=src[:start]+"var uniqueID int64\n            "+src[end:]
src=replace(src,"`SELECT title, COALESCE(released_by_peer_type,''), COALESCE(released_by_peer_id,0) FROM star_gift_catalog_revisions WHERE id=$1`, locked.RevisionID).Scan(&title,", """`SELECT nextval('unique_star_gift_id_seq'),title, COALESCE(released_by_peer_type,''), COALESCE(released_by_peer_id,0) FROM star_gift_catalog_revisions WHERE id=$1`, locked.RevisionID).Scan(&uniqueID,&title,""")
start=src.index("if _, err := tx.Exec(ctx, `\nINSERT INTO unique_star_gifts",src.index("func (s *StarGiftUpgradeStore) UpgradeStarGift"))
end=src.index("unique, found, err := NewStarGiftStore(tx).UniqueByID", start)
block=src[start:end]
assert block.count("tx.Exec(ctx,")==4
src=src[:start]+"""mint:=&poolInserts{Tx:tx}
            """+block.replace("tx.Exec(ctx,", "mint.Exec(ctx,")+"""if err:=mint.flush(ctx);err!=nil{return fmt.Errorf("mint gift: %w",err)}
            """+src[end:]
p.write_text(src)

# Form and settlement only need today's price and remaining supply. The
# preview carousel and the full attributes endpoint retain their own reads.
p=Path("internal/rpc/payments_star_gift_unique.go")
src=p.read_text()
src=replace(src, "preview, found, err := r.deps.Gifts.CollectiblePreview(ctx, saved.GiftID)", """prices,err:=r.deps.Gifts.CollectibleAvailability(ctx,[]int64{saved.GiftID})
    a,found:=prices[saved.GiftID]
    preview:=domain.StarGiftUpgradePreview{GiftID:saved.GiftID,UpgradeStars:a.UpgradeStars,Issued:a.Issued,SupplyTotal:a.SupplyTotal}""")
p.write_text(src)

# A checkout invalidates the full catalog. Never rebuild the entire catalog
# under the global mutex for each subsequent form in a burst.
p=Path("internal/app/stargifts/service.go")
src=p.read_text()
anchor="func (s *Service) GiftByID(ctx context.Context, id int64) (domain.StarGift, bool, error) {"
src=replace(src,anchor,"""func (s *Service) CheckoutGift(ctx context.Context,id int64)(domain.StarGift,bool,error) {
    if s.store==nil{return s.GiftByID(ctx,id)}
    return s.store.CatalogGift(ctx,id)
}

"""+anchor)
p.write_text(src)
p=Path("internal/rpc/payments_star_gifts.go")
src=p.read_text()
src=replace(src, """func (r *Router) starGiftFromCatalog(ctx context.Context, giftID int64) (domain.StarGift, error) {
	gift, ok, err := r.deps.Gifts.GiftByID(ctx, giftID)""","""func (r *Router) starGiftFromCatalog(ctx context.Context, giftID int64) (domain.StarGift, error) {
    lookup:=r.deps.Gifts.GiftByID
    if g,ok:=r.deps.Gifts.(interface{CheckoutGift(context.Context,int64)(domain.StarGift,bool,error)});ok{
        lookup=g.CheckoutGift
    }
    gift,ok,err:=lookup(ctx,giftID)""")
p.write_text(src)

# Avoid competing with a pending purchase for the same balance row when
# the one-time grant has already been applied. All actual debits remain locked.
p=root/"stars.go"
src=p.read_text()
anchor='out := domain.StarsBalance{UserID: userID}\n\tapplied := false\n\terr := withTx(ctx, s.db, "ensure stars grant"'
src=replace(src,anchor,"""if current,err:=s.GetBalance(ctx,userID);err!=nil || current.Granted {
        return current,false,err
    }
    """+anchor)
p.write_text(src)
