# Internal unique gift retirement: synthetic preflight only

This directory is not imported by FlyGram, has no database client, reads no files
at runtime, and exposes no endpoint. Run the six fixture tests from this directory:
`python -B -m unittest -v test_flygram_nft_retirement_fixture`. Do not supply production data.

The pinned native server has no operator retirement of issued unique gifts.
`payments.deleteStarGift` denies unique gifts; CraftStarGift can mint or mutate
another gift and credit expired/cancelled buyers through its normal workflow.
Neither operation is a substitute for a no-refund operator retirement. Requiring
balance invariance also means refusing any asset with an unresolved market or
withdrawal obligation instead of silently cancelling it.

## Scope and first isolated proof

Obtain a fresh, isolated non-public PostgreSQL restore with an isolated Redis and
test Android devices. Keep workers, bots, public endpoints and external wallet
providers unavailable. Establish a synthetic fixture first, then separately review
a restored copy. Use explicit unique IDs, exact owner and active saved-record IDs,
plus proven internal issuance rather than inferring provenance from a blank
wallet address. Include user-owned listed and unlisted examples, profile pins,
collections, status, wallet-card layout, message aliases, and accepted or expired
historical offers. Independently run funded-offer and wallet/withdrawal examples
that must be rejected. Channel-owned cases are deliberately rejected by this
fixture; user message retirement alone does not cover channel projections.

Take exact row versions/IDs of listings, collections, status, layouts, messages,
offers and withdrawal dependencies to generate the dependency fingerprint. In the
synthetic unit tests this value is invented; outside those tests it would need an
authoritative serializer and consistent snapshot. The manifest digest confirms a
fresh synthetic rehearsal only; it is not an authentication mechanism or an
authorization for any write. Count equality by itself does not detect drift.

## Invariants for a future native command

Only a future separately reviewed command can perform retirement. It needs a
privileged server-side operator capability, irreversible human confirmation of
exact immutable scope, reason and reviewed manifest, an idempotent request ID with
auditable result, and a fresh per-item authorization/snapshot comparison under
the same database transaction and lock order as collections, ownership, transfer,
resale, offers and withdrawal. Stop before mutation on mismatches (including a
new listing, funded offer, new owner, missing live record, or stale dependency
version). Prove concurrent retries can neither retire twice nor refund or debit.
Do not launch an operator endpoint or a production writer with this fixture.

On a synthetic implementation prove a terminal unique-gift state preserves
original identities and audit/receipt rows (sales, transfers, gifts, upgrades,
offers and ledger entries). Remove only active listings and refresh resale
projections; remove target saved IDs from collections and recompute collection
hashes; no implicit refunds or ledger reshaping. Validate public slug and app
deep-link as retired/unavailable without new actions, and historical cards as
read-only. Verify message updates on online and offline clients, including stable
message aliases and user PTS/outbox; test affected profile caches after restart.
Migration 0114 already clears only the affected collectible emoji status, with a
durable PTS/outbox event. Verify that on the isolated database and preserve
unrelated emoji status and wallet-card settings (wallet decorations revalidate
current ownership/liveness on read). Do not hard-delete shared asset blobs.

Compare before/after balances and historical ledgers, ordinary gifts, collectible
usernames, contacts, identities, verification, sessions and account data. Treat a
public URL that still presents an active collectable, a stale cached status or
action, or any drift in a protected row as failure. This document and its fixture
do not implement those writes and are not deployment instructions.
