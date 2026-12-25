package postgres

import (
    "context"

    "github.com/jackc/pgx/v5"
    "github.com/jackc/pgx/v5/pgconn"
)

// poolInserts is private to PublishCollectibleRevision. No statement in the
// batch consumes a command tag. Flush before making a revision visible.
type poolInserts struct {
    pgx.Tx
    batch pgx.Batch
}

func (w *poolInserts) Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error) {
    w.batch.Queue(sql, args...)
    if w.batch.Len() >= 48 {
        return pgconn.CommandTag{}, w.flush(ctx)
    }
    return pgconn.CommandTag{}, nil
}

func (w *poolInserts) flush(ctx context.Context) error {
    if w.batch.Len() == 0 {
        return nil
    }
    err := w.SendBatch(ctx, &w.batch).Close()
    w.batch = pgx.Batch{}
    return err
}
