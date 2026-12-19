# FlyGram: read-only readiness checks

Requires Python 3.11+; no Python dependencies, tokens, or hosted monitor.
Run the checks from a trusted operator machine. Neither command writes to a database.

## External HTTP liveness

```sh
python3 ops/readiness.py probe --timeout 8
```

Both the public portal and MTProto HTTP health endpoint must return HTTP 200.
A redirect, TLS/HTTP failure, or unexpected status produces exit code 1. The
probe never follows redirects, reads response bodies, logs headers, or checks
active accounts. Passing is not evidence that MTProto TCP, login, media,
PostgreSQL writes, or balances work. To watch continuously, add the command
to an existing no-cost scheduler and notify on status changes; no monitoring
service or recurring job is enabled by this branch.

## Verify a private backup offline

Use a decrypted copy of the approved custom-format PostgreSQL dump in a
private temporary directory. Keep the dump and decryption key out of GitHub,
CI, and public logs. Use `pg_restore` matching the dump producer (18 for the
December 18 archive) and compare to the digest from the trusted backup record,
not one calculated from the same file just before checking.

```sh
python3 ops/readiness.py verify-archive /private/backup/flygram.dump --sha256 EXPECTED_SHA256
```

This checks archive identity and renders the complete dump to discarded stdout
without connecting to PostgreSQL. It is not a restore trial and does not
establish schema compatibility, data completeness or Aiven readiness.

## Recovery rehearsal and Aiven gate

1. Restore a current, verified archive into a disposable **local PostgreSQL
   18** test database, not a production target. Record schema/table and
   per-table row-count comparisons, and sample account, message, balance
   and gift relationships without publishing records. Keep bot SQLite and
   media verification separate: neither is in this PostgreSQL archive.
2. Check Aiven's current allocated capacity, PostgreSQL version, extensions,
   permissions and connection ceiling. Measure database, index and free-space
   requirements from the isolated restore; archive size is not restored size.
   Do not treat the last-observed empty ~1 GB allocation as a standby for a
   source last observed near 750 MiB without that headroom check.
3. Measure lag and recovery objectives on isolated fixtures before considering
   any replication. Never enable failover to an empty or stale database.
   Aiven import, replication, traffic changes, and a new paid plan are not
   part of these checks.
