# Native FlyGram admin: gift market (read-only)

Status advertises can_read_gift_market only when this overlay is in the build.
The exact help.getDeepLinkInfo path flygram.admin.v1/gift-market uses the same
verified two-account native gate and rate/timeout as status/drops. No suffix,
cursor, query parameters, or write operation are supported.

Response:
{"version":1,"view":"gift_market","active_listings":2,"suspended_listings":1,"open_offers":1}

These are counts from the pinned native PostgreSQL star gift resale market only.
They do not count bot SQLite storefront listings, generic support tickets,
official TON sales outside this server, or NFT trade proposals. The native
listing suspension field is from upstream migration 0211. Offers count only
pending records whose expiration is strictly in the future; accepted,
cancelled, expired, and elapsed pending records are excluded.

No actor IDs, ledger rows, prices, gift rows, contacts, or message contents
are returned. The read is a single SQL statement, under the existing 4-second
authenticated admin context. The CI exercises the pinned HelpGetDeepLinkInfo
dispatcher, wrong-account/malformed-route denial, and PostgreSQL counts with
disposable synthetic records. No deploy or live reads are performed.
