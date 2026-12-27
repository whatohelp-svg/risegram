package postgres

import (
    "context"
    "errors"
    "fmt"
    "iter"
    "log"
    "sync"
    "time"

    "github.com/jackc/pgx/v5"
    "github.com/jackc/pgx/v5/pgconn"
    "telesrv/internal/domain"
    "telesrv/internal/store/postgres/sqlcgen"
)

// Only identical self-purchase paths may share the buyer's write lane.
// Never infer another purchase from quantity, or share a form or a receipt.
type flyGiftKey struct {
    store *StarGiftLifecycleStore
    buyer, gift, revision, price int64
}
type flyGiftOrder struct {
    ctx context.Context
    req domain.StarGiftPurchaseRequest
    result domain.StarGiftPurchaseResult
    err error
}
type flyGiftGroup struct {
    orders []*flyGiftOrder
    done chan struct{}
    committed bool
    err error
}
var flyGiftQueues = struct {
    sync.Mutex
    groups map[flyGiftKey]*flyGiftGroup
}{groups:make(map[flyGiftKey]*flyGiftGroup)}

func (s *StarGiftLifecycleStore) flySelfPurchase(ctx context.Context, req domain.StarGiftPurchaseRequest) (domain.StarGiftPurchaseResult,error) {
    key := flyGiftKey{s,req.BuyerUserID,req.GiftID,req.RevisionID,req.ChargeStars}
    o := &flyGiftOrder{ctx:ctx,req:req}
    flyGiftQueues.Lock()
    g := flyGiftQueues.groups[key]
    leader := g == nil
    if leader {
        g = &flyGiftGroup{done:make(chan struct{})}
        flyGiftQueues.groups[key] = g
    }
    g.orders = append(g.orders,o)
    if len(g.orders) >= 8 { delete(flyGiftQueues.groups,key) }
    flyGiftQueues.Unlock()
    if leader {
        s.flyRunGroup(ctx,key,g)
    } else {
        select {
        case <-g.done:
        case <-ctx.Done(): return domain.StarGiftPurchaseResult{},ctx.Err()
        }
    }
    if g.err != nil {return domain.StarGiftPurchaseResult{},g.err}
    if g.committed {return o.result,nil}
    if ctx.Err()!=nil {return domain.StarGiftPurchaseResult{},ctx.Err()}
    // Single order, or a rolled-back group (e.g. partial supply). Each
    // caller still gets its own stock, balance and idempotency checks.
    return s.flyBuyPrivate(ctx,req,nil)
}

func (s *StarGiftLifecycleStore) flyRunGroup(ctx context.Context,key flyGiftKey,g *flyGiftGroup) {
    defer close(g.done)
    time.Sleep(time.Millisecond)
    release,err:=s.messages.privateSendLanes.acquire(ctx,key.buyer,key.buyer)
    flyGiftQueues.Lock()
    if flyGiftQueues.groups[key]==g {delete(flyGiftQueues.groups,key)}
    flyGiftQueues.Unlock()
    if err!=nil {return}
    defer release()
    if len(g.orders)<2 {return}
    g.committed,g.err=s.flyCommitSelf(ctx,g.orders)
}

// Drive the normal purchase hooks in request order. iter.Pull suspends each
// at its next SQL statement. Only this loop touches the real transaction.
// Any divergence (duplicate, insufficient balance, etc.) aborts the group.
func (s *StarGiftLifecycleStore) flyCommitSelf(ctx context.Context,orders []*flyGiftOrder) (bool,error) {
    b,ok:=s.messages.db.(txBeginner)
    if !ok || len(orders)<2 {return false,nil}
    uid:=orders[0].req.BuyerUserID
    seen:=make(map[int64]bool)
    keys:=make(map[string]bool)
    for _,o:=range orders {
        if o.ctx.Err()!=nil || seen[o.req.FormID] || keys[o.req.CommandKey] {return false,nil}
        seen[o.req.FormID]=true
        keys[o.req.CommandKey]=true
    }
    tx,err:=b.Begin(ctx)
    if err!=nil {return false,err}
    defer tx.Rollback(context.WithoutCancel(ctx))
    if err=flyLockMessageUsers(ctx,tx,[]int64{uid},[]int64{uid});err!=nil{return false,err}
    base:=0
    if _,ok:=s.messages.boxIDs.(pgBoxIDAllocator);ok {
        maxID,err:=sqlcgen.New(tx).MaxMessageBoxID(ctx,uid)
        if err!=nil{return false,err}
        base=int(maxID)
    }
    steps:=make([]func()(flyGiftStep,bool),0,len(orders))
    for i,o:=range orders {
        box:=base+i+1
        if _,ok:=s.messages.boxIDs.(pgBoxIDAllocator);!ok {
            box,err=s.messages.boxIDs.NextBoxID(ctx,uid)
            if err!=nil{return false,err}
        }
        next,stop:=iter.Pull(func(yield func(flyGiftStep)bool){
            part:=&flyGiftTx{yield:yield,box:box}
            o.result,o.err=s.flyBuyPrivate(o.ctx,o.req,part)
        })
        defer stop()
        steps=append(steps,next)
    }
    for {
        var batch pgx.Batch
        for i,next:=range steps {
            if orders[i].ctx.Err()!=nil{return false,nil}
            step,ok:=next()
            if !ok {
                if orders[i].err!=nil || orders[i].result.Duplicate {return false,nil}
                continue
            }
            step(&batch)
        }
        if batch.Len()==0 {break}
        if batch.Len()!=len(orders) {return false,nil}
        if err:=tx.SendBatch(ctx,&batch).Close();err!=nil{flyGiftDBError("batch",err);return false,nil}
    }
    for _,o:=range orders {
        if o.ctx.Err()!=nil || o.result.Saved.ID<=0 {return false,nil}
    }
    // Never retry an ambiguous commit. A retransmission uses the original form.
    if err:=tx.Commit(ctx);err!=nil{return false,err}
    return true,nil
}

type flyGiftStep func(*pgx.Batch)
type flyGiftTx struct {
    pgx.Tx // only Exec and QueryRow are used by the pinned self-gift path
    yield func(flyGiftStep)bool
    box int
}
type flyGiftRow func(...any)error
func (r flyGiftRow) Scan(dst ...any)error{return r(dst...)}
func (t *flyGiftTx) QueryRow(ctx context.Context,sql string,args ...any)pgx.Row {
    return flyGiftRow(func(dst ...any)error{
        var err error
        if !t.yield(func(b *pgx.Batch){
            b.Queue(sql,args...).QueryRow(func(r pgx.Row)error{
                err=r.Scan(dst...)
                if errors.Is(err,pgx.ErrNoRows){return nil}
                return err
            })
        }) {return context.Canceled}
        return err
    })
}
func (t *flyGiftTx) Exec(ctx context.Context,sql string,args ...any)(pgconn.CommandTag,error) {
    var tag pgconn.CommandTag
    if !t.yield(func(b *pgx.Batch){
        b.Queue(sql,args...).Exec(func(x pgconn.CommandTag)error{tag=x;return nil})
    }) {return tag,context.Canceled}
    return tag,nil
}

// Keep each debit and its ledger row in a single statement. The conditional
// UPDATE checks funds on the locked version of the row.
func flyGiftDebit(ctx context.Context, tx pgx.Tx, uid, amount int64, peer domain.Peer, date int, reason domain.StarsTransactionReason,title string)(domain.StarsBalance,error){
    result:=domain.StarsBalance{UserID:uid}
    err:=tx.QueryRow(ctx,`WITH spent AS (
 UPDATE stars_balances SET balance=balance-$2,updated_at=now()
 WHERE user_id=$1 AND balance >= $2 AND $2>0 RETURNING user_id,balance,granted
), logged AS (
 INSERT INTO stars_transactions(user_id,peer_type,peer_id,amount,reason,title,description,date)
 SELECT user_id,$3,$4,-$2,$5,$6,'',$7 FROM spent RETURNING user_id
) SELECT balance,granted FROM spent JOIN logged USING(user_id)`,
        uid,amount,string(peer.Type),peer.ID,string(reason),title,date).Scan(&result.Balance,&result.Granted)
    if errors.Is(err,pgx.ErrNoRows){return domain.StarsBalance{},domain.ErrStarsInsufficient}
    if err!=nil{return domain.StarsBalance{},fmt.Errorf("gift debit: %w",err)}
    return result,nil
}

// Record only static schema identifiers and SQLSTATE. Never log bind values,
// form IDs, auth/session information or the database error detail.
func flyGiftDBError(action string,err error) {
    var dbErr *pgconn.PgError
    if errors.As(err,&dbErr) {
        log.Printf("gift write action=%s sqlstate=%s table=%s constraint=%s column=%s routine=%s",action,dbErr.Code,dbErr.TableName,dbErr.ConstraintName,dbErr.ColumnName,dbErr.Routine)
    } else if errors.Is(err,context.DeadlineExceeded) {
        log.Printf("gift deadline action=%s",action)
    }
}
