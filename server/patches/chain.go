package rpc

import (
	"context"
	"crypto/sha256"
	"fmt"
	"github.com/iamxvbaba/td/tg"
	"strconv"
)

// Read-only projection of the authenticated user's GRAM journal. One posting
// per block. The client verifies continuity and keeps a local checkpoint.
// No consensus, TON broadcast, database migration or write to the ledger.
func rgChain(ctx context.Context, uid int64, cursor string) (any, error) {
	before, err := strconv.ParseInt(cursor, 10, 64)
	if err != nil || before < 0 || rgGiftValuePool == nil {
		return nil, inputRequestInvalidErr()
	}
	rows, err := rgGiftValuePool.Query(ctx, `SELECT id,amount_nanoton,date FROM ton_transactions WHERE user_id=$1 AND ($2::bigint=0 OR id<$2) ORDER BY id LIMIT 10001`, uid, before)
	if err != nil {
		return nil, internalErr()
	}
	defer rows.Close()
	var ring [20]tg.WalletTransaction
	count := 0
	previous := "0"
	for rows.Next() {
		var id, amount int64
		var date int
		if count >= len(ring)*500 || rows.Scan(&id, &amount, &date) != nil {
			return nil, internalErr()
		}
		hash := fmt.Sprintf("%x", sha256.Sum256([]byte(fmt.Sprintf("RG1|%d|%d|%d|%d|%s", uid, id, date, amount, previous))))
		tx := tg.WalletTransaction{ID: strconv.FormatInt(id, 10), Amount: amount, Date: date, Incoming: amount > 0, Peer: &tg.WalletTransactionPeerUnsupported{}}
		tx.SetComment(previous)
		tx.SetTxHash(hash)
		ring[count%len(ring)] = tx
		previous = hash
		count++
	}
	if rows.Err() != nil {
		return nil, internalErr()
	}
	out := &tg.WalletTransactions{}
	for i := count - 1; i >= 0 && len(out.Transactions) < len(ring); i-- {
		out.Transactions = append(out.Transactions, ring[i%len(ring)])
	}
	if count > len(ring) {
		out.SetNextOffset("rg1:" + out.Transactions[len(ring)-1].ID)
	}
	return out, nil
}
