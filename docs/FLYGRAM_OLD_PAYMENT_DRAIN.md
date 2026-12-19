# Same-bot payment drain: pilot source and synthetic evidence

Before moving this bot token to a fresh generation, the old verified bot
must stay on its original bot SQLite file and original native PostgreSQL
ledger while its accepted/deferred work settles. This branch is staging
source only. It never invokes Telegram, opens a live database, requests a
refund, advances an offset, accepts consent, or enables polling on the
fresh generation.

On the original generation only, the optional FLYGRAM_OLD_PAYMENT_DRAIN=1
patch refuses invoice creation and every new pre-checkout, including owner
accounts. The ordinary maintenance gate's owner exemption is not a drain.
The patch leaves successful_payment handling and old-generation recovery
alone; do not replace their database references during drainage. If other
payment/bot consumers exist, their issuance and checkout gates must be
verified separately. Never acknowledge or discard their pending events
from a new/fresh dispatcher.

## Admission review, not an automatic permit

Record the exact old Bot ID (public metadata), old bot revision, SQLite
generation and native ledger generation as opaque IDs. Keep old SQLite,
native PostgreSQL, cache, mounted files and all runtime values intact.
With one old consumer on that exact generation, fence invoices/checkouts
and independently reconcile already accepted checkout IDs and platform
charges to paid deliveries/terminal receipts and native wallet job state.
The old source records purchases on successful-payment delivery, not when
pre-checkout is approved. Therefore SQLite cannot independently prove that
every already approved checkout is closed, and no merely empty queue or
waiting interval resolves that evidence gap.

The test-only readiness fixture needs two separate bound observations:
during original-consumer drain and after that consumer is stopped. Both
must have zero unmatched charges, unclosed accepted checkouts, old
provider updates, nonterminal purchases, native wallet jobs, undelivered
game results, processing market finalizations and native settlements.
Unknown observability fails closed. The provider-update high-water and
payment event sequence must not move between observations; any late work
returns the case to the original generation for review/reconciliation.
The observation spacing is a repeat-check floor, not payment finality.
Generation/fence/time/consumer-count mismatches refuse even a review
fingerprint. The digest is an immutable comparison aid for a reviewed
case file, not a signature, operator authority or proof of evidence.

No fixture opens a file-backed SQLite database; the exact count query is
exercised only against in-memory rows. Native and provider evidence are
explicitly independent externally reviewed observations, not inferred by
this code. Do not infer accepted checkout coverage from missing rows.
Telegram API getUpdates offset progression can acknowledge existing
updates and allowed_updates is not retroactive; no forced offsets,
negative offsets, purge/drop_pending_updates, or second poller.

Before actual steady state: present verified old-generation checkout
coverage and receipts to the operator, prove no late arrivals after
sealing, and separately approve a same-token owner-auth release capable
of checking the retained Bot ID and a real signed fresh-native owner
challenge. The current clean-hold source has no same-token override.
Until approved and tested against a staged cutover, keep the fresh token
unpolled and do not claim owner login is active.
