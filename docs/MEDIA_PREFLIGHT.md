# Offline FlyGram media recovery preflight

Use a **private, authorized copy**, never a public file link, CI artifact, live
mount, or production credentials. This tool reads a gzip-compressed tar and
optionally a local copy of the destination's blob directory. It creates no
files, extracts nothing, and never connects to Railway.

For the approved source export, the archive must have a top-level `blobs/`
directory, with temporary `blobs/_tmp/` excluded. A normal source command can
use `tar -czf FILE --exclude=blobs/_tmp -C SOURCE_PARENT blobs` if the operator
already has authorized access. Calculate and retain SHA-256 on the source and
verify against it on the receiving side.

On Linux with Python 3.11+:

```sh
python3 ops/media_preflight.py /private/old-blobs.tar.gz --sha256 EXPECTED_SHA256
python3 ops/media_preflight.py /private/old-blobs.tar.gz --sha256 EXPECTED_SHA256 \
  --compare-local-blobs /private/new-volume-copy/blobs
```

Use a stable, trusted local target snapshot (not a live mount). The summary
only displays counts: **missing** could be restored later; **identical** needs
no copy; **conflict** means keep the current file and investigate. Exit codes
are 0 for checks that pass without conflicts, 1 for invalid inputs, and 2 for
conflicts. Only ordinary relative blob paths are supported. The comparison
does not follow symlinks within the target. An archive larger than 1 GiB
compressed, 2 GiB expanded, 512 MiB per file, or 20,000 entries is rejected.

A passing preflight does not restore media. Do not upload or overwrite live
files from this tool. A separate approved, authenticated recovery must stage
the files and copy only missing ones, then test an old avatar and attachment
via fresh downloads from the app. If the destination changed after the local
snapshot, recheck before any later copy.
