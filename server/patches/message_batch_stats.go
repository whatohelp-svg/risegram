package postgres

import (
    "context"
    "time"

    "github.com/jackc/pgx/v5"
    "telesrv/internal/observability/dbtrace"
)

// Count each statement, but measure the latency of each network trip only once.
type flyBatchKey struct{}
type flyBatchTiming struct {
    last time.Time
    failed bool
}

func (queryStatsTracer) TraceBatchStart(ctx context.Context, _ *pgx.Conn, _ pgx.TraceBatchStartData) context.Context {
    if _, ok := dbtrace.FromContext(ctx); !ok {
        return ctx
    }
    return context.WithValue(ctx, flyBatchKey{}, &flyBatchTiming{last: time.Now()})
}

func (queryStatsTracer) TraceBatchQuery(ctx context.Context, _ *pgx.Conn, data pgx.TraceBatchQueryData) {
    timing, ok := ctx.Value(flyBatchKey{}).(*flyBatchTiming)
    if !ok {
        return
    }
    stats, _ := dbtrace.FromContext(ctx)
    now := time.Now()
    stats.Add(now.Sub(timing.last), data.Err)
    timing.last = now
    timing.failed = timing.failed || data.Err != nil
}

func (queryStatsTracer) TraceBatchEnd(ctx context.Context, _ *pgx.Conn, data pgx.TraceBatchEndData) {
    timing, ok := ctx.Value(flyBatchKey{}).(*flyBatchTiming)
    if ok && data.Err != nil && !timing.failed {
        stats, _ := dbtrace.FromContext(ctx)
        stats.Add(time.Since(timing.last), data.Err)
    }
}

var _ pgx.BatchTracer = queryStatsTracer{}
