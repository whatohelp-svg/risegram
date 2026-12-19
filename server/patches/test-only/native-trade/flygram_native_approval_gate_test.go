package postgres

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"telesrv/internal/domain"
)

// Nothing in this file ships: native storage is exercised through a local
// httptest handler, with a fixture actor bound in context instead of live auth.
type flyGramFixtureActor struct{}

const flyGramApprovalFixturePath = "/fixture/native-trade/approve"

func flyGramNativeApprovalGateEnabled() bool {
	return os.Getenv("FLYGRAM_NATIVE_APPROVAL_GATE") == "1"
}

func flyGramFixtureApprove(pool *pgxpool.Pool, enabled bool, tradeID string, settle func(context.Context, pgx.Tx, int) (string, error)) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !enabled || r.URL.Path != flyGramApprovalFixturePath {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		actor, ok := r.Context().Value(flyGramFixtureActor{}).(int64)
		if !ok || actor <= 0 {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		body := struct {
			Revision int32 `json:"revision"`
		}{}
		d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 512))
		d.DisallowUnknownFields()
		if d.Decode(&body) != nil || d.Decode(new(any)) != io.EOF || body.Revision < 1 {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		ctx := r.Context()
		tx, err := pool.Begin(ctx)
		if err != nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		defer tx.Rollback(ctx)
		var a, b int64
		var rev int32
		var aa, ba, cancelled bool
		var receipt string
		err = tx.QueryRow(ctx,
			"SELECT actor_a,actor_b,revision,approved_a,approved_b,receipt,cancelled FROM flygram_native_trade_gate_fixture WHERE id=$1 AND $2 IN (actor_a,actor_b) FOR UPDATE",
			tradeID, actor).Scan(&a, &b, &rev, &aa, &ba, &receipt, &cancelled)
		if errors.Is(err, pgx.ErrNoRows) {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if err != nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		if cancelled || rev != body.Revision {
			w.WriteHeader(http.StatusConflict)
			return
		}
		if receipt == "" {
			aa = aa || actor == a
			ba = ba || actor == b
			if aa && ba {
				receipt, err = settle(ctx, tx, int(rev))
				if err != nil || receipt == "" {
					w.WriteHeader(http.StatusServiceUnavailable)
					return // no consent, movements or receipts are committed
				}
			}
			_, err = tx.Exec(ctx, "UPDATE flygram_native_trade_gate_fixture SET approved_a=$2,approved_b=$3,receipt=$4 WHERE id=$1",
				tradeID, aa, ba, receipt)
			if err != nil {
				w.WriteHeader(http.StatusServiceUnavailable)
				return
			}
		}
		if err = tx.Commit(ctx); err != nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		if receipt == "" {
			w.WriteHeader(http.StatusAccepted)
			return
		}
		w.WriteHeader(http.StatusOK)
		_, _ = io.WriteString(w, receipt)
	})
}

func flyGramNativeApprovalGateFixture(t *testing.T, ctx context.Context, pool *pgxpool.Pool, lifecycle *StarGiftLifecycleStore, giftReq domain.StarGiftTransferRequest, uniqueID, savedID int64) {
	t.Helper()
	origin, target := giftReq.ActorUserID, giftReq.To.ID
	tradeID := "gate-" + giftReq.CommandKey
	if err := installFlyGramFixtureDrafts(ctx, pool); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _, _ = pool.Exec(context.Background(), "DROP TABLE IF EXISTS flygram_native_trade_draft_fixture,flygram_native_trade_gate_fixture") })
	const gramUnits int64 = 7
	oldDraft := flyGramNativeDraft{uniqueID, int64(giftReq.Ref.MsgID), gramUnits-1}
	newDraft := flyGramNativeDraft{uniqueID, int64(giftReq.Ref.MsgID), gramUnits}
	for range 2 {
		if err := createFlyGramFixtureProposal(ctx, pool, tradeID, origin, target, oldDraft); err != nil {
			t.Fatal(err)
		}
	}
	if err := createFlyGramFixtureProposal(ctx, pool, tradeID, origin, target, newDraft); !errors.Is(err, errFlyGramFixtureConflict) {
		t.Fatalf("changed terms reused a proposal-creation identity: %v", err)
	}
	if err := changeFlyGramFixtureProposal(ctx, pool, tradeID, target+1000000, 1, &newDraft); !errors.Is(err, errFlyGramFixtureMissing) {
		t.Fatalf("nonparticipant changed offer: %v", err)
	}
	cancelledID := "cancelled-" + tradeID
	if err := createFlyGramFixtureProposal(ctx, pool, cancelledID, origin, target, oldDraft); err != nil {
		t.Fatal(err)
	}
	for range 2 {
		if err := changeFlyGramFixtureProposal(ctx, pool, cancelledID, target, 1, nil); err != nil {
			t.Fatal(err)
		}
	}
	f := newAuthorizedWalletTransferStore(t, pool, NewMessageStore(pool))
	walletReq, err := f.prepare(ctx, domain.WalletGramTransferRequest{
		FromUserID: origin, ToUserID: target, AmountNanoton: gramUnits,
		Reason: domain.StarsReasonTransfer, Date: giftReq.Date, CommandKey: "gate-gram-" + giftReq.CommandKey,
	})
	if err != nil {
		t.Fatal(err)
	}
	command := fmt.Sprintf("%s:ref:%d:%d", giftReq.CommandKey, origin, giftReq.Ref.MsgID)
	snapshot := func() [9]int64 {
		t.Helper()
		var x [9]int64
		err := pool.QueryRow(ctx, "SELECT "+
			"(SELECT owner_peer_id FROM unique_star_gifts WHERE id=$1),"+
			"(SELECT owner_peer_id FROM peer_star_gifts WHERE id=$2),"+
			"(SELECT msg_id FROM peer_star_gifts WHERE id=$2),"+
			"COALESCE((SELECT balance_nanoton FROM ton_balances WHERE user_id=$3),0),"+
			"COALESCE((SELECT balance_nanoton FROM ton_balances WHERE user_id=$4),0),"+
			"(SELECT count(*) FROM star_gift_transfer_commands WHERE command_key=$5),"+
			"(SELECT count(*) FROM wallet_gram_commands WHERE command_key=$6),"+
			"(SELECT count(*) FROM message_boxes WHERE owner_user_id IN ($3,$4)),"+
			"(SELECT count(*) FROM ton_transactions WHERE user_id IN ($3,$4))",
			uniqueID, savedID, origin, target, command, walletReq.CommandKey).
			Scan(&x[0], &x[1], &x[2], &x[3], &x[4], &x[5], &x[6], &x[7], &x[8])
		if err != nil {
			t.Fatal(err)
		}
		return x
	}
	before := snapshot()
	if before[0] != origin || before[1] != origin || before[2] != int64(giftReq.Ref.MsgID) || before[3] < gramUnits || before[5] != 0 || before[6] != 0 {
		t.Fatalf("invalid fixture seed: %v", before)
	}

	var calls, writes atomic.Int32
	var abort atomic.Bool
	held := make(chan int32, 1)
	release := make(chan struct{})
	finish := sync.OnceFunc(func() { close(release) })
	defer finish()
	abort.Store(true)
	settle := func(ctx context.Context, tx pgx.Tx, revision int) (string, error) {
		calls.Add(1)
		terms, err := loadFlyGramFixtureDraft(ctx, tx, tradeID, int32(revision))
		if err != nil || terms != newDraft || revision != 2 {
			return "", fmt.Errorf("fixture settlement intent is not the approved immutable revision: %v", err)
		}
		messages := NewMessageStore(tx)
		gs := *lifecycle
		gs.db, gs.messages = tx, messages
		gift, err := gs.TransferStarGift(ctx, giftReq)
		if err != nil {
			return "", fmt.Errorf("native gift: %w", err)
		}
		wallet, err := NewWalletTransferStore(tx, messages, 0).TransferWalletGram(ctx, walletReq)
		if err != nil {
			return "", fmt.Errorf("native GRAM: %w", err)
		}
		if gift.Unique.ID != uniqueID || gift.Unique.Owner != giftReq.To || gift.Saved.MsgID <= 0 || wallet.TransactionID <= 0 {
			return "", fmt.Errorf("invalid native results")
		}
		writes.Add(1)
		if abort.Load() {
			return "", fmt.Errorf("fixture interruption after both native stores wrote")
		}
		var pid int32
		if err := tx.QueryRow(ctx, "SELECT pg_backend_pid()").Scan(&pid); err != nil {
			return "", err
		}
		held <- pid
		select {
		case <-release:
		case <-ctx.Done():
			return "", ctx.Err()
		}
		return fmt.Sprintf("%d:%d", gift.Saved.MsgID, wallet.TransactionID), nil
	}
	on := flyGramFixtureApprove(pool, true, tradeID, settle)
	post := func(h http.Handler, actor int64, body string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(http.MethodPost, flyGramApprovalFixturePath, bytes.NewBufferString(body))
		if actor > 0 {
			r = r.WithContext(context.WithValue(ctx, flyGramFixtureActor{}, actor))
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w
	}
	expect := func(w *httptest.ResponseRecorder, status int) {
		t.Helper()
		if w.Code != status {
			t.Fatalf("approval status=%d want=%d body=%q", w.Code, status, w.Body.String())
		}
	}
	expect(post(flyGramFixtureApprove(pool, false, tradeID, settle), origin, "{\"revision\":1}"), http.StatusNotFound)
	expect(post(on, 0, "{\"revision\":1}"), http.StatusUnauthorized)
	expect(post(flyGramFixtureApprove(pool, true, cancelledID, settle), origin, "{\"revision\":1}"), http.StatusConflict)
	expect(post(on, target+1000000, "{\"revision\":1}"), http.StatusNotFound)
	expect(post(on, origin, "{\"revision\":1,\"actor\":999}"), http.StatusBadRequest)
	expect(post(on, origin, "{\"revision\":1}"), http.StatusAccepted)
	if err := changeFlyGramFixtureProposal(ctx, pool, tradeID, target, 1, &newDraft); err != nil {
		t.Fatal(err)
	}
	if err := changeFlyGramFixtureProposal(ctx, pool, tradeID, origin, 1, nil); !errors.Is(err, errFlyGramFixtureConflict) {
		t.Fatalf("late cancel accepted a stale revision: %v", err)
	}
	var oldAmount, revisionRows int64
	if err := pool.QueryRow(ctx, "SELECT (SELECT gram_units FROM flygram_native_trade_draft_fixture WHERE id=$1 AND revision=1),(SELECT count(*) FROM flygram_native_trade_draft_fixture WHERE id=$1)", tradeID).Scan(&oldAmount, &revisionRows); err != nil || oldAmount != oldDraft.gramUnits || revisionRows != 2 {
		t.Fatalf("edit overwrote the old revision or inserted extra rows: %d %d %v", oldAmount, revisionRows, err)
	}
	expect(post(on, target, "{\"revision\":1}"), http.StatusConflict)
	expect(post(on, target, "{\"revision\":2}"), http.StatusAccepted)
	if calls.Load() != 0 || snapshot() != before {
		t.Fatal("approval/denial without both consents changed native state")
	}

	expect(post(on, origin, "{\"revision\":2}"), http.StatusServiceUnavailable)
	if calls.Load() != 1 || writes.Load() != 1 || snapshot() != before {
		t.Fatal("failed final approval did not roll back both native legs")
	}
	var aa, ba bool
	var receipt string
	if err := pool.QueryRow(ctx, "SELECT approved_a,approved_b,receipt FROM flygram_native_trade_gate_fixture WHERE id=$1", tradeID).Scan(&aa, &ba, &receipt); err != nil || aa || !ba || receipt != "" {
		t.Fatalf("failed consent leaked: %v %v %q (%v)", aa, ba, receipt, err)
	}

	abort.Store(false)
	results := make(chan *httptest.ResponseRecorder, 2)
	approve := func() { results <- post(on, origin, "{\"revision\":2}") }
	go approve()
	var pid int32
	select {
	case pid = <-held:
	case early := <-results:
		t.Fatalf("first approval returned before the lock checkpoint: %d %q", early.Code, early.Body.String())
	case <-time.After(5 * time.Second):
		t.Fatal("first approval did not reach the lock checkpoint")
	}
	go approve()
	wait, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	for {
		var blocked bool
		if err := pool.QueryRow(wait, "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND $1=ANY(pg_blocking_pids(pid)))", pid).Scan(&blocked); err != nil {
			t.Fatalf("did not observe the duplicate approval blocked on the first: %v", err)
		}
		if blocked {
			break
		}
		select {
		case early := <-results:
			t.Fatalf("duplicate approval returned before taking its expected lock: %d %q", early.Code, early.Body.String())
		case <-time.After(10 * time.Millisecond):
		}
	}
	finish()
	first, second := <-results, <-results
	expect(first, http.StatusOK)
	expect(second, http.StatusOK)
	if first.Body.String() == "" || first.Body.String() != second.Body.String() || calls.Load() != 2 {
		t.Fatalf("duplicate did not replay original receipt once: %q %q calls=%d", first.Body.String(), second.Body.String(), calls.Load())
	}
	if err := changeFlyGramFixtureProposal(ctx, pool, tradeID, target, 2, nil); !errors.Is(err, errFlyGramFixtureConflict) {
		t.Fatalf("late cancellation accepted a completed trade: %v", err)
	}
	after := snapshot()
	if after[0] != target || after[1] != target || after[2] <= 0 ||
		after[3] != before[3]-gramUnits || after[4] != before[4]+gramUnits ||
		after[5] != 1 || after[6] != 1 || after[7] != before[7]+4 || after[8] != before[8]+2 {
		t.Fatalf("wrong committed values: before=%v after=%v", before, after)
	}
	ref := domain.SavedStarGiftRef{Owner: giftReq.To, MsgID: int(after[2])}
	gift, found, err := NewStarGiftStore(pool).GetByRef(ctx, ref)
	if err != nil || !found || gift.ID != savedID {
		t.Fatalf("committed owner-side ref not found: %+v %v %v", gift, found, err)
	}
	t.Log("fixture immutable create/edit/cancel preserved revision history and denied stale or cancelled approval; native gift, GRAM and receipt rolled back on failure and committed once under simultaneous approvals")
}
