# Model animation JSON deduplication: isolated draft

**Not a deployment.** This directory is not used by Railway, Docker, the
server's migration runner, or the bot. The SQL requires an explicitly marked
synthetic-only session and a local socket (no TCP server address). Do not run
it against a live database or expose real payloads while testing it.

## What changes and what cannot change

- Scope is `star_gift_collectible_models.animation_json` only. The existing
  model row, primary key, revision association, composite ownership foreign
  keys, document ID, recorded digest, and all metadata stay in place.
- Duplicate content moves to a separate immutable JSONB table. A recorded
  digest is only a candidate filter. Groups and existing payload matches
  use byte equality of the stored JSONB canonical text. A second, independent
  trigger check compares canonical bytes and every non-storage field on each
  relocation. Numeric forms like `1` and `1.0` stay separate if their stored
  text is different. Missing or malformed legacy digests remain inline.
- The pinned server reads model JSON in `listAnimatedCollectibleAttributes`
  (only with `includeAnimationJSON`) and `CollectibleAnimationJSON`.
  `patch_collectible_reads.py` makes these two reads use inline-or-shared
  JSON. Patterns, regular gift catalog animations, original TGS loading/
  validation, document identities, rarity, ownership joins and minting
  references do not change. Text delivered by the two JSON reads is preserved,
  rather than substituted from a different source.
- The unchanged native writers are publication/reimport in
  `PublishCollectibleRevision` and cross-craft in
  `insertCrossCraftAttributes`. They continue writing validated JSON inline.
  There is no new runtime write, verification bypass, or automatic background
  compaction. An explicitly rerun isolated sweep can attach newly written
  duplicates to an earlier exact shared payload. A new, unique animation stays
  inline.
- The pinned published-model guard remains in place during normal use.
  During a single exclusive transaction it is replaced with a stricter
  storage-move-only guard, then restored before commit. The original trigger,
  function and enabled state are checked before changing anything. Errors
  abort the transaction. Recovery rehydrates exact values inline before
  retiring any compatible reader; it does not delete rows or shared payloads.

## Run the synthetic regression

Use a **new disposable PostgreSQL database** reachable through a Unix socket.
No fixture statement should run against an existing FlyGram database.

```sh
createdb flygram_model_dedup_test
psql -X -d flygram_model_dedup_test -f server/offline/model-animation-dedup/fixture.sql
```

The fixture verifies unaffected owner/model/document associations, exact JSON
(including explicitly mismatched content under a repeated recorded digest),
pattern isolation, model immutability, immutable shared payloads, reimport
and cross-craft writer shape, repeated sweeps, and exact rehydration.
It creates synthetic tables in the empty local database; it does not connect to
Neon or Railway. Validated offline with PGlite 0.6.3 (PostgreSQL 19 WASM) and the pinned
Go readers over pgx on loopback. The hosted PostgreSQL 18 instance and an
actual Android render were not tested.

To check source compatibility in a separate disposable checkout, check out
gramsrv `18511c2227b3cf4f4006ea3fc63ac10910f55530` and run:

```sh
python server/offline/model-animation-dedup/patch_collectible_reads.py /path/to/disposable/gramsrv
```

The helper asserts exact upstream anchors and writes only the two relevant
reader changes. It is not an application installer.

For an optional Go read-through test, create the same synthetic fixture over a
local Unix connection and run the following. The Go test only reads a loopback
database whose name ends in `_test`; if your local setup uses only Unix sockets,
enable a temporary loopback listener on the synthetic PostgreSQL instance, not
the live service.

```sh
TEST_DB=flygram_model_dedup_test
DRAFT="$PWD/server/offline/model-animation-dedup"
UPSTREAM=/path/to/disposable/gramsrv
psql -X -v ON_ERROR_STOP=1 -d "$TEST_DB" \
  -c "SET flygram.model_dedup_fixture = 'synthetic-only'" \
  -f "$DRAFT/02_dedup.sql" -f "$DRAFT/reader_fixture.sql"
cp "$DRAFT/reader_fixture_test.go" "$UPSTREAM/internal/store/postgres/flygram_model_animation_fixture_test.go"
(cd "$UPSTREAM" && FLYGRAM_MODEL_FIXTURE_DSN="postgresql://127.0.0.1/$TEST_DB?sslmode=disable" \
  go test ./internal/store/postgres -run '^TestFlyGramModelAnimationDualReadsFixture

## Ordering for any later staging review

1. Verify a restorable backup and test the exact intended PostgreSQL version
   with all migrations in an isolated environment; inventory every reader,
   exporter, restore tool and running replica. Apply additive schema only.
2. Validate the dual readers against all-inline data, then ensure **all**
   readers are upgraded and verify unchanged owned gift rendering and catalog
   readability. No payload reduction yet.
3. In a separately approved, isolated staging window, measure exact repeats
   and lock/space impact before considering a data move. The draft uses an
   exclusive lock; it is not safe to launch as a background production job.
   After a move, verify model and ownership counts, exact JSON checks and TGS
   availability. To revert, rehydrate first; the original reader must not see
   null inline values.
4. PostgreSQL does not immediately return TOAST space to the filesystem after
   changing payloads. Measure relation/TOAST sizes separately from logical
   payload size. Returning physical disk space may require a separately
   planned maintenance operation or verified restore, with sufficient spare
   storage; this draft performs neither. The reported ~148 MiB is a
   theoretical packed-size upper estimate, not a measured saving.

Before any production design, benchmark locks and WAL/storage overhead using
a restore, and review the final operational plan separately. Nothing in this
branch authorizes deleting NFTs, old drops, media, or backups.
 -count=1)
```

## Ordering for any later staging review

1. Verify a restorable backup and test the exact intended PostgreSQL version
   with all migrations in an isolated environment; inventory every reader,
   exporter, restore tool and running replica. Apply additive schema only.
2. Validate the dual readers against all-inline data, then ensure **all**
   readers are upgraded and verify unchanged owned gift rendering and catalog
   readability. No payload reduction yet.
3. In a separately approved, isolated staging window, measure exact repeats
   and lock/space impact before considering a data move. The draft uses an
   exclusive lock; it is not safe to launch as a background production job.
   After a move, verify model and ownership counts, exact JSON checks and TGS
   availability. To revert, rehydrate first; the original reader must not see
   null inline values.
4. PostgreSQL does not immediately return TOAST space to the filesystem after
   changing payloads. Measure relation/TOAST sizes separately from logical
   payload size. Returning physical disk space may require a separately
   planned maintenance operation or verified restore, with sufficient spare
   storage; this draft performs neither. The reported ~148 MiB is a
   theoretical packed-size upper estimate, not a measured saving.

Before any production design, benchmark locks and WAL/storage overhead using
a restore, and review the final operational plan separately. Nothing in this
branch authorizes deleting NFTs, old drops, media, or backups.
