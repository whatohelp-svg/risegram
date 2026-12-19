# Same existing auth bot: isolated owner Mini App proof

Telegram specifies a private-chat inline `web_app` button, not a reply keyboard,
and an HTTPS direct POST using `Telegram.WebApp.initData`.
https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app

This branch adds zero live routes. It tests synthetic outbound-only invite and
code calls, direct HTTP explicit current-Terms consent, exact authenticated
Telegram owner and fresh reserved native phone/generation, a signed launch after
issue, an expiring nonce and one-use consent. It returns no OTP or application
session to the web form; the normal native sign-up still verifies its OTP.
The native owner is not assigned an account ID before registration and no native
privilege is granted here. There is no queue read, ack, webhook mode change,
real Bot API, Telegram test device, refund, or deployment.

Before use: authenticate fresh native signed delivery with a separate secret
unavailable to old generation plus positively verified target and old producer
fence. Verify existing bot ID and private owner chat independently, confirm the
bot can send there and that same-bot inline HTTPS Web Apps launch with this URL
on the owner device. In particular confirm Telegram client preserves the `c`
fragment when adding its own launch data; don't substitute an unauthenticated
link if it doesn't. Lock route/domain to reviewed source, serve exact
versioned Terms, no URL analytics/default access logs with credentials, prove
HTTP consent writes only fresh owner and exact current version, recheck live
fresh ledger identity, retain short-lived bounded state and bind approved
fresh ingress only. For multi-replica/restart/retry, replace process-local state
with a fresh transactional replay journal (no OTP logs); this fixture deliberately
does not resend an ambiguous delivery. Add rate limits and bounded send timeout.
Use `sendMessage` only for the private owner invite/OTP (with protected content
as supported); never call sendData/answerWebAppQuery/getUpdates, never change a
webhook, and never start a dispatcher. Test actual new APK sign-up and validate
new native ID before any grant. Distinct generations can share the same Telegram
bot identity only when fresh component is outbound-only and independently
routed. One Railway process cannot simultaneously use original and fresh ledgers
through the same singleton DB path; either a separate verified route/service or
reviewed split routing/processes is needed if preserving live old processing.
No extra Railway capacity or ingress has been verified.

## Follow-up: isolated journal and native ingress

The extra test route accepts only the deployed native signed delivery wire format
(timestamp + raw body, with an independently injected fresh producer key), and binds
the configured generation out of band. It cannot dispatch non-login events and does
not choose an owner from request data. Synthetic two-route tests use an independent
SQLite journal under a test directory; durable delivery ID + query uniqueness and
current Terms version are committed before private code dispatch. OTPs and link
nonces live only in memory. After restart an old delivery is never resent; user must
request a fresh native code. Journal stores consent for this fresh owner flow only.
No changes to original site router, shared DB, payment code, original bot dispatcher,
or incoming production native webhook. One replica is assumed; any multi-replica
rollout needs sticky challenge routing or secure shared challenge state and retry
semantics tested against the actual native producer. Journal replay record should
be bounded with a reviewed retention policy before use.

Do not wire this test namespace to production: still missing narrow native provider
selection that uses the new endpoint/key only for the reserved fresh owner, with
the old producer unable to sign it, plus real Terms revision and separately
proven HTTPS/Bot API sender deployment. Verify real Telegram launch, actual
registration and no queue mutation, with no auto-privileging, before rollout.

## Exact native selector seam (source only)

`tests/fresh_owner_native_selector` compiles against the actual pinned
`otpdelivery.Sender` interface. Integration point would be pinned Go
`cmd/telesrv/main.go:1226–1229` where it creates the ordinary OTP webhook sender;
the current `TELESRV_OTP_WEBHOOK_URL/SECRET` are process-global and are untouched.
Opting out returns the exact same configured sender. Opting in routes only the
configured canonical owner phone + login_sms + sms after a freshly observed
trusted database generation proof. Normal users and other flows go unchanged
to the ordinary sender; the owner branch never substitutes the old provider
on an unavailable/wrong fresh realm or ambiguous delivery. Full clean launch
still requires a verified fresh ordinary registration/consent path; using a
legacy credential or SQLite store for either ordinary or owner consent is not
acceptable. No current realm verifier, staging environment or real sender is
registered by this test helper.

## Integrated isolated boot

The integration fixture uses the original aiohttp readiness middleware and
Telegram initData validator verbatim, with exact Terms source revision bound in
the fresh-file journal; an isolated executable uses pinned Go Sender and
Webhook implementations (live endpoint hard-disabled).

It tests boot default-off (zero files and routes), wrong realm, blocked before
readiness, unchanged ordinary native delivery, exact fresh owner Go webhook to
aiohttp, explicit current Terms acceptance, one actual serialized Bot API
private code to a local mock, and persisted fresh-only receipt. It exercises
the native **delivery boundary** rather than Android auth.sendCode/signUp:
no auth key, account, transport session, production startup or Telegram update
access is involved. Direct Bot API client serialization is loopback only.

## Executable clean-realm validation candidate

A CI-only job drives the pinned native process over MTProto against disposable
PG18 and Redis. The test derives its real client/startup setup from the pinned
executable roundtrip test. The host checks the exact synthetic database,
generation marker and clean migration before accepting a fresh webhook request.
The client completes Terms through the signed Mini App fixture, retrieves only
the generated synthetic code from the loopback mock Bot API sink, submits it
to the real native SignIn, and performs SignUp. SQL asserts one registered
synthetic user and the separate SQLite file asserts one consent receipt.
The OTP test bridge is never registered in a real site. This QA sets webhook
settings only on a disposable process solely for the synthetic attempt; it does
not change the global provider in repository production code or deployment.
