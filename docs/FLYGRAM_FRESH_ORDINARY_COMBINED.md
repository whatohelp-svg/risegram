# Default-off ordinary FlyGram candidate

On this branch only, existing aiohttp startup and single Telegram dispatcher
have one new early private-launch seam; legacy handlers remain unchanged.
The exact private command `/start flygram_fresh` first obtains a one-time,
Telegram-ID-bound invitation from the fresh service. A user's explicit
Terms consent and current Telegram-signed inline Mini App `initData`
must match that private invitation. No raw OTP, legacy account IDs, payment
rows or Telegram update offsets are touched. Fresh grants assign only from the
dual-sealed ordinary-number block, one number per verified actor.

Before mount and on each invite/grant, validate the incumbent SQLite
read-only and native PostgreSQL read-only markers: exact generation and bounds,
required trigger/constraint inventory, and the digest of the exact catalog
stored in the same local transaction as each guard. The remote connection
must be certificate-verified and target approved old native DB (not the
fresh database). Only aggregate seal metadata is queried. Missing/tampered
fence blocks fresh work without diverting any old account operations. Drain
fresh enrollment before considering changes to an old seal; after any fresh
number is issued existing seals may not be removed. Use a separate directory
for fresh consent, with permissions and maximum rate/retention reviewed
before any rollout.

## Exact native hook that still does not exist

No production adapter sets `FreshNativeRegistrationBridge`, so switching on
the feature alone will not mount the registration endpoint. The missing real
bridge must attest both of these operations for the same generation:

1. Fresh native signed login-SMS ingress receives an unforgeable generation
   (per-fresh HMAC key), canonical phone, delivery ID, TTL and code from the
   existing webhook provider only. Grant lookup is a trusted in-process
   `FreshEnrollment.grant_for_native_delivery` read and may return only the
   exact private Telegram ID, no old DB fallback. A durable one-shot delivery
   receipt is required. No code may go to the Mini App or a caller-supplied
   destination; production transport and private contact must be verified.
2. Pinned native `internal/app/auth/service.go:1184` consumes a verified
   registration code (`ConsumeSignUpVerified` at :1230), creates the native
   user (:1263) and binds the native authorization (:1272). The RPC
   `internal/rpc/auth.go:906` binds the actual session user. Add a durable,
   ordered completion/outbox linked to that successful native account/session
   and the exact fresh delivery grant: generation, canonical phone, opaque
   grant/delivery ID, authenticated new native user ID and a replay key.
   The current provider callback happens *before* account creation and cannot
   stand in for this receipt. Never accept browser-supplied user ID, deduce
   completion from a generic phone query, or attach any owner/payment role.

Synthetic tests exercise dual guards on incumbent-schema SQLite and pinned
PG18, private invitations and consent/number allocation, and fail closed
after removing one test trigger. The synthetic public site is not mounted in
production and no production OTP/native linkage is claimed. Before ordinary
traffic, independently verify exact Telegram inline launch/fragment handling
and the native completion bridge; keep the old poller and ledger untouched.
