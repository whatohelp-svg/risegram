package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Test-only typed storage slice; production cannot import or route it.
// Addresses are trusted participants; terms contain no caller identity.
type flyGramNativeDraft struct {
	giftID, ownershipRef, gramUnits int64
}

func (d flyGramNativeDraft) valid() bool {
	return d.giftID > 0 && d.ownershipRef > 0 && d.gramUnits > 0
}

var errFlyGramFixtureMissing = errors.New("fixture trade or participant not found")
var errFlyGramFixtureConflict = errors.New("fixture trade state or revision changed")

func installFlyGramFixtureDrafts(ctx context.Context, pool *pgxpool.Pool) error {
	return withTx(ctx, pool, "create fixture drafts", func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, "CREATE TABLE flygram_native_trade_gate_fixture (id text PRIMARY KEY, actor_a bigint NOT NULL CHECK(actor_a>0), actor_b bigint NOT NULL CHECK(actor_b>0 AND actor_a<>actor_b), revision int NOT NULL CHECK(revision>0), approved_a bool NOT NULL DEFAULT false, approved_b bool NOT NULL DEFAULT false, receipt text NOT NULL DEFAULT '', cancelled bool NOT NULL DEFAULT false, CHECK (NOT cancelled OR receipt=''))"); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, "CREATE TABLE flygram_native_trade_draft_fixture (id text NOT NULL REFERENCES flygram_native_trade_gate_fixture(id), revision int NOT NULL CHECK(revision>0), editor bigint NOT NULL, gift_id bigint NOT NULL CHECK(gift_id>0), ownership_ref bigint NOT NULL CHECK(ownership_ref>0), gram_units bigint NOT NULL CHECK(gram_units>0), PRIMARY KEY(id,revision))")
		return err
	})
}

func insertFlyGramFixtureDraft(ctx context.Context, tx pgx.Tx, id string, revision int32, editor int64, draft flyGramNativeDraft) error {
	_, err := tx.Exec(ctx, "INSERT INTO flygram_native_trade_draft_fixture(id,revision,editor,gift_id,ownership_ref,gram_units) VALUES($1,$2,$3,$4,$5,$6)",
		id, revision, editor, draft.giftID, draft.ownershipRef, draft.gramUnits)
	return err
}

func loadFlyGramFixtureDraft(ctx context.Context, tx pgx.Tx, id string, revision int32) (flyGramNativeDraft, error) {
	var draft flyGramNativeDraft
	err := tx.QueryRow(ctx, "SELECT gift_id,ownership_ref,gram_units FROM flygram_native_trade_draft_fixture WHERE id=$1 AND revision=$2", id, revision).
		Scan(&draft.giftID, &draft.ownershipRef, &draft.gramUnits)
	return draft, err
}

func createFlyGramFixtureProposal(ctx context.Context, pool *pgxpool.Pool, id string, actor, recipient int64, draft flyGramNativeDraft) error {
	if id == "" || actor <= 0 || recipient <= 0 || actor == recipient || !draft.valid() {
		return errFlyGramFixtureConflict
	}
	return withTx(ctx, pool, "create fixture proposal", func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, "INSERT INTO flygram_native_trade_gate_fixture(id,actor_a,actor_b,revision) VALUES($1,$2,$3,1) ON CONFLICT DO NOTHING", id, actor, recipient)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 1 {
			return insertFlyGramFixtureDraft(ctx, tx, id, 1, actor, draft)
		}
		var a, b int64
		if err := tx.QueryRow(ctx, "SELECT actor_a,actor_b FROM flygram_native_trade_gate_fixture WHERE id=$1 FOR UPDATE", id).Scan(&a, &b); err != nil {
			return err
		}
		if a != actor || b != recipient {
			return errFlyGramFixtureMissing
		}
		original, err := loadFlyGramFixtureDraft(ctx, tx, id, 1)
		if err != nil {
			return err
		}
		if original != draft {
			return errFlyGramFixtureConflict
		}
		return nil
	})
}

func changeFlyGramFixtureProposal(ctx context.Context, pool *pgxpool.Pool, id string, actor int64, expected int32, draft *flyGramNativeDraft) error {
	if draft != nil && !draft.valid() {
		return errFlyGramFixtureConflict
	}
	return withTx(ctx, pool, "change fixture proposal", func(tx pgx.Tx) error {
		var actual int32
		var receipt string
		var cancelled bool
		err := tx.QueryRow(ctx, "SELECT revision,receipt,cancelled FROM flygram_native_trade_gate_fixture WHERE id=$1 AND $2 IN (actor_a,actor_b) FOR UPDATE", id, actor).
			Scan(&actual, &receipt, &cancelled)
		if errors.Is(err, pgx.ErrNoRows) {
			return errFlyGramFixtureMissing
		}
		if err != nil {
			return err
		}
		if expected <= 0 || expected != actual || receipt != "" {
			return errFlyGramFixtureConflict
		}
		if cancelled {
			if draft == nil {
				return nil // cancellation replay of the same revision
			}
			return errFlyGramFixtureConflict
		}
		if draft == nil {
			_, err := tx.Exec(ctx, "UPDATE flygram_native_trade_gate_fixture SET cancelled=true,approved_a=false,approved_b=false WHERE id=$1", id)
			return err
		}
		old, err := loadFlyGramFixtureDraft(ctx, tx, id, actual)
		if err != nil || old == *draft {
			return err
		}
		if err := insertFlyGramFixtureDraft(ctx, tx, id, actual+1, actor, *draft); err != nil {
			return err
		}
		_, err = tx.Exec(ctx, "UPDATE flygram_native_trade_gate_fixture SET revision=revision+1,approved_a=false,approved_b=false WHERE id=$1", id)
		return err
	})
}
