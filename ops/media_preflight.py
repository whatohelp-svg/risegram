#!/usr/bin/env python3
"""Compare a verified private blobs tar.gz with a local copy, without extracting."""

import argparse
import errno
import gzip
import hashlib
import os
import re
import stat
import sys
import tarfile
import zlib
from collections import Counter
from pathlib import Path

MIB = 1024 * 1024
MAX_COMPRESSED = 1024 * MIB
MAX_EXPANDED = 2048 * MIB
MAX_FILE = 512 * MIB
MAX_ENTRIES = 20_000
CHUNK = MIB
COMPONENT = re.compile(r"[A-Za-z0-9_+.-]{1,255}")


class UnsafeArchive(ValueError):
    pass


class BoundedReader:
    def __init__(self, fp):
        self.fp = fp

    def tell(self):
        return self.fp.tell()

    def read(self, size):
        # tarfile consumes small headers (and optional filename metadata) through this
        # reader. Reject wide reads before allocating anything close to the limit.
        if not 0 <= size <= MIB or self.tell() + size > MAX_EXPANDED:
            raise UnsafeArchive("expanded archive or metadata exceeds limits")
        return self.fp.read(size)

    def seek(self, offset):
        if not 0 <= offset <= MAX_EXPANDED:
            raise UnsafeArchive("expanded archive exceeds limits")
        return self.fp.seek(offset)


def summary_location(name):
    if name.startswith("./"):
        name = name[2:]
    path = name.split("/")
    if (path[0] != "blobs" or len(path) > 20 or
            any(p in (".", "..") or not COMPONENT.fullmatch(p) for p in path)):
        raise UnsafeArchive("invalid member path (archive must have a blobs/ root)")
    if len(path) > 1 and path[1] == "_tmp":
        raise UnsafeArchive("temporary blobs must be excluded from the archive")
    return tuple(path[1:])


def file_digest(stream, size=None):
    digest = hashlib.sha256()
    remaining = size
    while remaining is None or remaining > 0:
        data = stream.read(CHUNK if remaining is None else min(CHUNK, remaining))
        if not data:
            if remaining is not None:
                raise UnsafeArchive("truncated blob")
            break
        digest.update(data)
        if remaining is not None:
            remaining -= len(data)
    return digest.digest()


def compare_blob(root_fd, parts, size, source_digest):
    """Open beneath trusted root without following symlinks, even in parent components."""
    parent = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent)
            parent = child
        # O_NONBLOCK protects this check from a FIFO substituted before open.
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as existing:
            st = os.fstat(existing.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size != size:
                return "conflict"
            match = file_digest(existing, size) == source_digest and not existing.read(1)
            return "identical" if match else "conflict"
    except FileNotFoundError:
        return "missing"
    except (NotADirectoryError, UnsafeArchive):
        return "conflict"
    except OSError as error:
        if error.errno == errno.ELOOP:
            return "conflict"
        raise
    finally:
        os.close(parent)


def scan(raw, target_fd):
    counts = Counter()
    types = {}
    parents = set()
    with gzip.GzipFile(fileobj=raw) as decompressed:
        bounded = BoundedReader(decompressed)
        with tarfile.open(fileobj=bounded, mode="r:") as archive:
            for member in archive:
                counts["entries"] += 1
                if counts["entries"] > MAX_ENTRIES:
                    raise UnsafeArchive("too many archive entries")
                parts = summary_location(member.name)
                if parts in types:
                    raise UnsafeArchive("duplicate member path")
                ancestors = [parts[:i] for i in range(len(parts))]
                if any(types.get(parent) == "file" for parent in ancestors):
                    raise UnsafeArchive("non-directory member used as a parent")
                if member.isdir():
                    if member.size != 0:
                        raise UnsafeArchive("directory has nonzero size")
                    types[parts] = "dir"
                    parents.update(ancestors)
                    continue
                if (member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or
                        member.sparse is not None or not parts or parts in parents):
                    raise UnsafeArchive("only regular, non-sparse blobs and directories are allowed")
                counts["bytes"] += member.size
                if not 0 <= member.size <= MAX_FILE or counts["bytes"] > MAX_EXPANDED:
                    raise UnsafeArchive("blob size or total bytes exceed limits")
                types[parts] = "file"
                parents.update(ancestors)
                with archive.extractfile(member) as data:
                    digest = file_digest(data, member.size)
                counts["blobs"] += 1
                if target_fd is not None:
                    counts[compare_blob(target_fd, parts, member.size, digest)] += 1
            # tarfile stops at its first empty header; validate both end markers and
            # drain gzip to verify its CRC. Reject additional concatenated tar payload.
            bounded.seek(archive.offset)
            if bounded.read(1024) != b"\0" * 1024:
                raise UnsafeArchive("missing tar end markers")
        while True:
            block = bounded.read(CHUNK)
            if not block:
                break
            if any(block):
                raise UnsafeArchive("unexpected data after tar end markers")
    if not counts["blobs"]:
        raise UnsafeArchive("archive has no blobs")
    return counts


def preflight(archive, expected, target=None):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise UnsafeArchive("expected SHA-256 must be 64 hex digits")
    fd = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as raw:
        st = os.fstat(raw.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= MAX_COMPRESSED:
            raise UnsafeArchive("expected a local regular archive within the compressed size limit")
        if file_digest(raw, st.st_size).hex() != expected.lower() or raw.read(1):
            raise UnsafeArchive("archive SHA-256 mismatch")
        raw.seek(0)
        target_fd = None
        try:
            if target is not None:
                target_fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            counts = scan(raw, target_fd)
        finally:
            if target_fd is not None:
                os.close(target_fd)
        after = os.fstat(raw.fileno())
        if (st.st_size, st.st_mtime_ns, st.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise UnsafeArchive("archive changed during preflight")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--compare-local-blobs", type=Path)
    args = parser.parse_args()
    try:
        counts = preflight(args.archive, args.sha256, args.compare_local_blobs)
    except UnsafeArchive as error:
        print(f"preflight failed: {error}", file=sys.stderr)
        return 1
    except (OSError, tarfile.TarError, EOFError, zlib.error):
        print("preflight failed: cannot read local archive or comparison directory", file=sys.stderr)
        return 1
    print(f"archive verified: {counts['blobs']} blobs, {counts['bytes']} bytes")
    if args.compare_local_blobs is not None:
        print("local comparison: " + ", ".join(
            f"{counts[key]} {key}" for key in ("missing", "identical", "conflict")
        ))
    print("dry run only: no blobs extracted, replaced, or uploaded")
    return 2 if counts["conflict"] else 0


if __name__ == "__main__":
    sys.exit(main())
