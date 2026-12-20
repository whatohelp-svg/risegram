# Bin 999 split seal: review only, nothing applied

Chosen for planning only: index 999 in the existing app-internal 10k-bin
namespace. Not an assignment or telecom claim. Both earlier aggregate
checks were clear at their snapshots. On this exact-a96 branch the startup
hook is **unarmed** and performs only a one-bin read-only child audit. An
explicit arm is a separately reviewed one-line change setting
ARMED_STARTUP_GENERATION to the independently verified immutable fresh realm
generation. No Railway variable/config changes, new route, webhook call, or
second poller. The old allocator skips a valid sealed bin under SQLite's
ordinary allocation write lock; guards still catch every known write path.
Old outside-bin login, normal API, and payment consumer retain their path.

## Approval and preflight

Approve one precise reserved bin, one exact existing SQLite service/volume,
the exact old native primary, same non-secret expected generation on both
stores, and the operational short window. Approve source-only redeploy
separately if SSH is unavailable, including its exact SHA and confirmation
that the held Railway config will **not** be promoted. No approval for test
accounts, client routing, data resets, held variables, or charges is implied.
Dry CI first; then verify a read-only snapshot of the same two incumbent
stores immediately before applying (the child remains dry on this SHA).
Keep fresh sources/default-off enrollment unreachable throughout.

* **SQLite identity and permissions:** same live bot's explicit DB_PATH,
  documented original /data/risegram.db, canonical regular mounted file,
  current schema, same opened inode/live WAL. Existing bot principal needs
  write/lock rights to original SQLite and WAL for apply. Child is concurrent
  with unchanged polling, with bounded latch, busy timeout and VM deadline.
  A safe skip or timeout is not a reservation.
* **PostgreSQL identity and permissions:** existing old database
  risegram_live, writable primary, independently matched approved direct
  host, TLS verify-full, explicitly supplied verified DB principal with
  CREATE in public plus ownership/ALTER authority on the two guarded
  relations. Migration DDL is in one local transaction; no role is assumed.
  Native target flygram_fresh is categorically not this command's old target.
* **Avoid held deployment promotion:** if authorized Railway SSH to the
  exact existing deployment is available, prefer running this reviewed
  module in-place with the original volume, with no environment update,
  restart, service recreation or staged accept. If not, the armed source
  rebuild is viable **only** via a proven source-only deployment that keeps
  the currently deployed effective environment unchanged. Railway connector
  has no file exec, and this review does not establish a safe connector
  primitive for that held patch. Do not click Apply/Accept/Deploy Staged
  Changes, clear the held settings, point source config at fresh, or use a
  redeploy whose handling of staged changes is unknown. If the platform
  cannot guarantee source-only, stop and use authorized running-service SSH.

## Sequential executable operations (not run)

1. Independently record approved generation and direct native hostname
   out of logs. From reviewed source, dry startup on old SQLite (does not
   get approvals merely because there are zeros); PostgreSQL read-only
   `python -m incumbent_number_seal postgres --mode preflight --generation
   <approved> --expected-host <approved-host>` with an already approved
   FLYGRAM_APPROVED_OLD_NATIVE_DSN in the operator process only. Never echo
   credentials or copy a DB file. Preflight logs only the bin index and
   aggregate overlap counts by audited relation order.
2. After explicit write approval, seal SQLite first. Either authorized SSH
   within the original container with the reviewed modules and
   `python -m incumbent_number_seal sqlite --mode apply --generation <approved>`,
   or the separately approved exact armed source build above. This takes
   BEGIN IMMEDIATE, rechecks every overlap and either writes all guards +
   matching checksum marker or rolls back. Verify independently with
   sqlite --mode verify before continuing. If a child was killed or did
   not confirm success, verify before retrying; it may already have committed.
3. With exact SQLite seal verified, same generation and fresh issuance
   still gated off, run postgres --mode apply using the same options above.
   Takes exclusive local relation locks and checks overlaps under those
   locks before constraints + checksum commit. Then postgres --mode verify
   and reverify SQLite. Either side zero overlap alone is not a seal;
   partial install is not a paired seal. Unknown/failure: stop, leave
   existing guard in place, no fresh allocation and no invented success.
4. Only after both independently confirmed matching seals, separately
   authorize a low-traffic private canary on the already isolated
   fresh service (no new paid resource requested). Keep public routing
   off; one opted-in test grant under the verified same-bot/private launch,
   verify fresh sole owner-neutral account/receipt/replay and normal
   incumbent login/payment health. A canary issuance is real issuance:
   treat the bin as no longer removable thereafter.

## Rollback

Before **any** fresh issuance, with independently attested fresh journal,
native realm and disabled routes proving none, an authorized operator may
verify then run exact mode remove with --attest-unissued on each store.
The switch is an external operator attestation, not proof by itself. Do
not schedule automatic rollback, remove just one guard while issuing, or
reopen this bin after any canary/user allocation. Stop fresh traffic first
while preserving old queue/DB and both guards. If SSH unavailable, a
removal would require a separate source-only approved operation; this
branch does not add a hidden startup rollback or external SQL route.
Return the short audit startup source separately, without reverting
the skip shim while a valid reservation remains or applying held settings.
