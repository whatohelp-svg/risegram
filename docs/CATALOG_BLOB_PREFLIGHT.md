# Offline recovery of native gift artwork

This tool is **review/staging only**. It does not query a database or server, deploy, modify
an existing blob tree, or change documents, catalog revisions, issued NFTs, prices or
inventory. Python 3.8+ is supported on Linux with the no-follow file flags. For local
test fixtures only, see `python3 server/tools/test_catalog_blob_preflight.py server/tools/catalog_blob_preflight.py`.

## Scope and storage contract

Pinned MTProto upstream `18511c2227b3cf4f4006ea3fc63ac10910f55530`,
`internal/app/files/blobfs.go`: `LocalFS.PutReader` hashes the exact uploaded bytes;
`pathFor` maps key `abcdef...` to `<blob-root>/ab/cd/abcdef...`. `GetRange`
serves ranges from that same object. On this FlyGram base, the added image fallback
tries `/usr/share/telesrv/gift-blobs/<sha256>` after an absent mounted file. Docker
constructs the fallback using bundled `data/` artwork and archive members, not every
historically uploaded object. Content served for one document must not be assembled
from a different model, pattern, or merely similar animation.

An authorized source should export metadata only for the selected native catalog artwork:
- Base: `star_gift_catalog.active_revision_id` → `star_gift_catalog_revisions.document_id`.
- Model and pattern: `star_gift_collectible_models.document_id` and
  `star_gift_collectible_patterns.document_id` on selected catalog revisions. To cover
  examples already issued, include their linked model/pattern revision; do not export
  owner profiles or ID fields and do not change issued NFT records.
- Resolve each selected document through its indexed local file/blob metadata
  to the authoritative **exact indexed size**, **SHA-256 of stored bytes** (lowercase
  hex), **object key**, and backend. No filename guesses, no DB JSON hash in place
  of the stored-byte hash and no collection-wide private media sweep. Keep the
  export private.

Inventory shape (substitute actual authorized values, not the abbreviated example):

```json
[
  {"backend":"localfs","object_key":"<64 lowercase hex>","sha256":"<same hex>","size":1234,"roles":["base"]},
  {"backend":"localfs","object_key":"<64 lowercase hex>","sha256":"<same hex>","size":5678,"roles":["model","pattern"]}
]
```

## Preflight with an offline, read-only copy

```sh
python3 server/tools/catalog_blob_preflight.py /tmp/selected-catalog-blobs.json \
  --blob-root /path/to/offline-current-blob-snapshot \
  --trusted-snapshot /path/to/approved-older-blob-snapshot \
  --asset data/standard/5168043875654172773.tgs \
  --trusted-zip 'data/pools/Hoarse Horse.zip'
```

Flags naming sources may be repeated. Snapshots are accessed only at the selected
exact keys (regular-file fanout or flat); they are never broadly walked. Curated archives
are explicitly selected and read without member extraction. Optional `--animation-json`
accepts a local authorized Lottie JSON file and tries deterministic gzip candidates,
but only a byte-identical hash+size can match. Historic metadata may not preserve
original compressed bytes, JSON ordering or gzip header, so a non-match remains
unresolved. Files larger than 2 MiB need separate review; the tool will not guess.

`present` is a verified existing exact file; `match` is a trusted exact source;
`conflict` is a nonmatching existing file/path/link and must not be overwritten;
`missing/unprobed` means no source has matched. Exit status 2 means unresolved rows,
1 is an invalid input/unsafe preflight error, and 0 means all rows verified or matched.
A rerun with `--stage` creates a new private `/tmp/flygram-verified-blobs-...` tree
using the exact two-level fanout and atomic no-overwrite writes; snapshot inputs
remain untouched. `staged` describes that temporary copy only. Do not use staged
data if the run had an input error; reconcile unresolved/conflicting objects first.

After a separate review and authorized server-access handoff, an operator can
transfer only approved staged objects into an isolated target, revalidate SHA-256
and size at the destination, and test a fresh native `upload.getFile` for one base
gift, one model and one pattern referenced by the expected catalog revision.
Do not substitute artwork, reroute to a placeholder, delete an issued NFT, or
claim recovery until those bytes render in the relevant client views.
