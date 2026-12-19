# Paired Secret Santa test evidence (no hosted runtime)

This artifact-only job pairs these revisions:

- Server stage candidate `a1005d97d57c6f0314bda34324e483bf475943d6` (runtime files unchanged).
- Native source `18511c2227b3cf4f4006ea3fc63ac10910f55530`, with the already tested protected-text patch.
- Android Santa QA gate `f8de8f45268589da0999e42c836378b807ce25b2`.

The fixture creates an in-memory native bot, supergroup and user. It exercises
the real native Bot API handler and message history (including a protected
private message) and the native app-config dispatcher + username resolver.
A fixture-only Help service exposes an account-bound response; withholding
or revoking it is verified in the same scenario. Its typed native response
and actual bot identity are passed as a synthetic artifact to the **exact**
Android QA gate class. No hard-coded alternate bot or positive mock is fed
into the JVM check. The job does not generate an APK, start MTProto network
login, send into an external chat, or use any real account or PostgreSQL.

The regular server CI separately covers Secret Santa polling and persisted
assignments with a disposable PostgreSQL fixture. Neither lane replaces
an on-device check. Before enabling the feature outside this fixture:

1. Provision an isolated MTProto/HTTP service, separate QA SQLite and
   PostgreSQL, a dedicated native QA bot, two synthetic users and an
   allowlisted QA supergroup. Keep the producer sandbox-only.
2. Implement a QA-only account-specific app-config provider that emits the
   capability only for a running, reachable worker whose native bot peer is
   current. This job's synthetic Help service is not a runtime provider.
3. Build a separately identified and signed-backend QA APK and verify both
   routes are isolated, the user starts with no stored session data, and the
   row opens the right bot without automatically posting. Verify real QA
   opt-ins, draw, protected DMs, visible profile links, and a revoked gate.
4. Production activation, if requested after QA, needs its own readiness,
   scope and rollback review; the tested Android code is QA-only and the
   existing release cannot show it.
