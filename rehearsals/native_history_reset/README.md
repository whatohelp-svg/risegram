# Synthetic FlyGram native history-reset rehearsal

This is not a CLI or an operator endpoint. The branch workflow overlays a Go test
on pinned `iamxvbaba/gramsrv@18511c2227b3cf4f4006ea3fc63ac10910f55530`, the
upstream revision used in the FlyGram Dockerfile, without deploying FlyGram or
using any production ID, connection or secret. The test refuses a DSN different
from the dedicated ephemeral localhost CI database. Do not port this test to a
real database or change its local guard.

The synthetic retained supergroup uses two different usernames for one peer
(editable plus collectible), and the retained broadcast uses a distinct peer.
The harness checks public alias resolution, access hashes, roles/rights, visible
genesis message ID 1 and monotonic message PTS after native for-everyone clear.
It tests unauthorized clear rejection, a distinct non-kept native soft-delete,
both-sided private mailbox revoke after an earlier one-sided clear, two durable
same-account authorization bindings, an untouched ordinary gift and its protected
service-conversation reference, exact pre-existing Stars receipts and balance,
and pre-existing audit rows. It seeds 1,002 messages via native send, asserts a
bounded first page and multiple delete batches; a separate pinned RPC test covers
fanout. Durable authorization rows are tested, not current Android device
sessions. The synthetic test is not a full patched application or a live-client
smoke test.

Before a separate isolated restore rehearsal review the retained peers and all
dependent assets, linked discussion/monoforum relations, draft/pin/projected tops,
and desired handling of Saved Messages, secret chat and scheduled messages.
The pinned bulk history clear does not cascade a broadcast post's linked
discussion root. Verify that relation in the old snapshot and separately test the
native per-message cascade if it exists. Preserve gift service message references
when removal makes the referenced gift unusable; blanket processing may not be
possible. Admin-log history and soft-deleted media are not erased by clearing
visible conversations. Restoring a whole DB into production would roll back
unrelated later events; do not use that as an undo button. Stage and verify a
private recovery copy, and review an exact allowlist and per-batch converged
client state before considering a separate production change.

No account, collectible, verification, session, balance, or gift mutator is
delivered. This branch contains only a synthetic fixture and branch-local CI.
