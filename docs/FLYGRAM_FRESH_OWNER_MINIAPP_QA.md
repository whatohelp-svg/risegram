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
