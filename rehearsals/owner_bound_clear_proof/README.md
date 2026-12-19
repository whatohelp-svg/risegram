# Fixed-alias owner clear: disposable concurrency/atomicity proof only

This branch is a native Go **test overlay** against the pinned gramsrv commit
and a dedicated localhost PostgreSQL 18 container. It guards its DSN and fixture
version. It contains no operational command, mutation script, real IDs,
production auth headers, credentials or sessions, admin route or deployment.
Only generated fixture peers are touched in CI.

The fixture accepts no target ID from a candidate command. It dynamically
resolves the active `chat` and `group` aliases and requires their exact
same live non-forum megagroup, personally confirmed creator and active creator
membership, an unchanged canonical binding (peer/owner/access hash, PTS,
strictly positive cutoff, and a single-batch visible count), its intact
creation marker, and no detected gift, schedule, linked discussion/monoforum
or reverse-link dependency. Test inputs use freshly allocated identities and
a mock verified actor parameter; there is no credential handling.

The pinned native ChannelStore accepts a pgx transaction and starts Begin,
which is a savepoint. The test owns a SERIALIZABLE transaction, adopts
row-lock ordering alias then channel then creator membership with a bounded
lock wait, calls normal native ForEveryone clear with validated MaxID, and
places the test receipt and durable channel delete event under the same
outer commit. It exercises non-owner rejection, stale approval after a
send, native concurrent send and alias edit attempts, rollback after receipt
staging, exact receipt replay, conflicting approval rejection, and the same
identity/member aliases and unrelated peer after completion. Only one normal
native page is allowed; any continuation or unexpected post-state aborts.
The plain hash in the fixture is not a real authorization token.

## Remaining requirements before a production design

A trusted operator capability and separate native-owner verification without
impersonation must be bound to a fresh exact review and environment. Actual
server dispatch currently emits online channel fanout after calling its
store. A test-only tx-backed store has no shared cache or session dispatcher;
durable deletion event must be consumed and fanout scheduled only **after**
outer commit, with retryable audit/delivery recovery and invalidation of
the affected caches. Test rollback, duplicate and crash recovery including
ambiguous external transport on a private restored copy.

The row fence here targets tested native send and alias writes. SERIALIZABLE
alone is not proof that every inbound link, gift, scheduler or privileged
maintenance mutation shares that fence. Test each real writer path or bind
a supported quiescence/atomic conflict policy for those dependencies, and
verify durable user/PTS convergence after reconnect. The live query's current
count is not authority to select a different peer or clear messages newer than
its explicitly reviewed bound. This fixture does not authorize or implement
live cleanup. Broadcast, direct-message and NFT operations are excluded.
