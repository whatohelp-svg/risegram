# Pristine FlyGram catalog: offline release gate

This is a read-only asset preflight on a clean relaunch, not a migration or a
catalog import. Nothing here starts an admin API, enables any sale, contacts a
live service, or edits historical data. The 18 previously selected missing
historical originals (11 base, 4 model, 3 pattern) are a separate archival
recovery task. A new object with matching artwork is **not** recovery of those
historical document references.

## What the pinned server actually initializes

- MTProto base FlyGram commit `a96f1c1d41ca908e02d428121c555719e3b0c5e2` pins
  gramsrv `18511c2227b3cf4f4006ea3fc63ac10910f55530`. Startup migrates the
  database and seeds other media collections, not the native gift catalog.
  The `gift-blobs` image stage copies known files from `data/` by hash for
  read-only fallback, not rows, gifts, prices, inventory, or base card assets
  linked to Telegram documents. A pristine database does not display gifts from
  those files alone.
- The bot's SQLite `seed_catalog` adds collection metadata only.
  `native_drops.py` is a separate publisher tied to existing administrator
  drop configuration. Do not use its background loop as a clean seed or
  an asset validator: it can write and enable sales, and most collections can
  fetch original/craft assets externally. Presence of Jelly Bunny, Plush Pepe,
  Precious Peach or Signet Ring pool archives is not proof of a fully offline
  or approved native publication. Bundled standalone assets in `data/standard/`
  likewise do not create cards.
- Hoarse Horse has a fully bundled source path in the pinned publisher:
  `asset` reads `Original.tgs` and `pool_material` uses the same archive for
  models/patterns/backdrops without refreshing craft metadata from outside.
  This proves source provenance/closure, not compatibility of every member.

## Reproduce structural QA, without PostgreSQL or the app

From a checkout of the pinned public source data, use this review branch's
offline checker; never pass production files or URLs:

```sh
python3 server/tools/pristine_catalog_qa.py 'data/pools/Hoarse Horse.zip'
```

Pinned **public archive** SHA-256:
`fc31c8c0a42df84ac9b78b010ca53801d129d06e5d318e55a9ce10f1fcf56046`.
The program checks real archive/file closure, a bounded single gzip stream,
JSON/Lottie shape and timing, and self-contained import constraints mirrored
from pinned `internal/app/stargifts/animation.go` (not a renderer).
At this pin, one base, 116 models, and 200 patterns pass structurally.
`models88.tgs` (public model **Lightning Star**) has Lottie expressions and is
rejected by the ordinary operator import policy; it has no external image assets.
The 80 backdrops are catalog color metadata, not animation files.
The script exits nonzero on any rejected member. Do not strip unsupported
content, swap artwork, ignore model indices, or switch to another import pathway
to make a failing original pass.

## What remains before claiming the new catalog works

In a separately approved isolated clean database, use the actual pinned Go
operator preparation and a native client render harness, without enabling any
sales. Give every approved fixture its exact archive member identity and catalog
role. Preserve source identity, calculate the actual normalized importer output
SHA-256 and size (raw source TGS hash may differ), verify the staged blob's hash
and size, then verify its exact byte ranges through the native document fetch.
Render at least a base card, a model and a pattern in the target client, using
the unchanged bytes; check nonempty visible frames and absence of external asset
fetch. Record rejection of the known incompatible model, rather than silently
using a substitute. No database import, render or cutover was run by this QA.
