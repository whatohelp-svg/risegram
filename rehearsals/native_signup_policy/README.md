# Optional native FlyGram onboarding: synthetic policy fixture

This directory is not imported by FlyGram and cannot change memberships. Run
`python -B -m unittest -v test_signup_policy_fixture` in this directory.

The only contemplated targets are newly created `@chat` (supergroup) and
`@devblog` (broadcast), after the new clean generation is independently
verified. Persist the server's generation identity, native owner identity,
exact peer ID and immutable entity instance, normalized alias, correct type,
and owner review revision. A missing alias, duplicate match, expired review,
alias recreation, peer identity change or type change means do not offer or
join. Do not paste or follow public Telegram URLs to populate this registry.

After a genuinely new account finishes native login, bind an immutable signup
receipt to the authenticated account instance in that same database
generation. Existing users and returning/imported/recycled accounts are not
eligible. Show optional unchecked choices for the two verified targets. A
choice binds the specific target and review revision; skipping is valid.
Do not run a past-accounts scan, background bulk job, silent join or retry
after a user leaves. Topic or invite restrictions remain native.

A future integration must call the existing **native authenticated user join
route** as the current authenticated account, with server-side target
resolution. Do not manufacture identity contexts or use the lower-level
storage join to bypass RPC permission checks. A legitimate join request
stays pending, a banned or inaccessible peer remains blocked, active
membership is treated as already done, and unknown delivery is reconciled
before retry. Persist guarded idempotent outcomes and validate target generation
and identity under the same supported transaction/fence as the native join.
The fixture models policy only, not native concurrency, consent UI, receipt
persistence, or delivery.

The separate clean-relaunch guard disables the legacy native autojoin and
Python legacy seeding when `FLYGRAM_CLEAN_RELAUNCH_BOOT=1`; this fixture does
not re-enable that path. No runtime deployment is part of this branch.
