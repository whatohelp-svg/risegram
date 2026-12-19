#!/usr/bin/env python3
"""Offline recovery preflight for native catalog artwork; no network or live writes."""
import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import gzip
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
from zipfile import BadZipFile, ZipFile

HASH = re.compile(r"[0-9a-f]{64}\Z")
MAX_BLOB = 2 * 1024 * 1024
MAX_ENTRIES = 10000
BLOCK_BUDGET = 256 * 1024 * 1024
DIR = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE = os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
ROLES = {"base", "model", "pattern"}
ASSETS = {".tgs", ".webp", ".png", ".jpeg", ".jpg"}


def open_beneath(root, components, directory=False):
    """Walk directories without following symbolic links, then open file read-only."""
    with ExitStack() as stack:
        fd = os.open(os.path.sep, DIR)
        stack.callback(os.close, fd)
        absolute = Path(os.path.abspath(root))
        for part in (*absolute.parts[1:], *components[:-1]):
            fd = os.open(part, DIR, dir_fd=fd)
            stack.callback(os.close, fd)
        return os.open(components[-1], DIR if directory else FILE, dir_fd=fd) if components else os.dup(fd)


def read_regular(root, parts, wanted_sizes):
    with os.fdopen(open_beneath(root, parts), "rb") as src:
        info = os.fstat(src.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size not in wanted_sizes:
            return None
        data = src.read(info.st_size + 1)
        return data if len(data) == info.st_size else None


def blob_parts(key):
    return (key[:2], key[2:4], key)


def load_manifest(path):
    with os.fdopen(open_beneath(path.parent, (path.name,)), "rb") as src:
        info = os.fstat(src.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 2 * MAX_BLOB:
            raise ValueError("Invalid manifest size/type")
        items = json.load(src)
    if not isinstance(items, list) or not 0 < len(items) <= MAX_ENTRIES:
        raise ValueError("Expected a non-empty indexed asset manifest")
    result = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Manifest row must be an object")
        key = item.get("sha256")
        size = item.get("size")
        roles = item.get("roles")
        if (item.get("backend") != "localfs" or not isinstance(key, str) or not HASH.fullmatch(key)
                or item.get("object_key") != key or type(size) is not int or not 0 < size <= MAX_BLOB
                or not isinstance(roles, list) or not roles or not set(roles) <= ROLES):
            raise ValueError("Rejecting row outside exact LocalFS catalog scope")
        previous = result.setdefault(key, {"size": size, "roles": set()})
        if previous["size"] != size:
            raise ValueError("Conflicting indexed sizes for the same object")
        previous["roles"].update(roles)
    return result


def blob_status(root, key, size):
    try:
        data = read_regular(root, blob_parts(key), {size})
    except FileNotFoundError:
        return "missing"
    except OSError:
        # Do not reinterpret links, permission errors, or malformed fanout as missing.
        return "conflict"
    return "present" if data is not None and sha256(data).hexdigest() == key else "conflict"


def stage_exact(stage, key, data):
    destination = stage.joinpath(*blob_parts(key))
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".verified-", dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        # Atomic, ready-to-read and no overwrite, even in a collision/race.
        os.link(temporary, destination, follow_symlinks=False)
    finally:
        os.unlink(temporary)


def safe_member(info):
    name = PurePosixPath(info.filename)
    kind = stat.S_IFMT(info.external_attr >> 16)
    return (not name.is_absolute() and ".." not in name.parts and "\\" not in info.filename
            and not info.is_dir() and kind in (0, stat.S_IFREG) and name.suffix.lower() in ASSETS
            and not info.flag_bits & 1)


def scan(args):
    inventory = load_manifest(args.manifest)
    stage = None
    if args.blob_root:
        fd = open_beneath(args.blob_root, (), directory=True)
        os.close(fd)
    status = {key: blob_status(args.blob_root, key, row["size"]) if args.blob_root else "unprobed"
              for key, row in inventory.items()}
    remaining = {key for key, state in status.items() if state in {"missing", "unprobed"}}
    if args.stage:
        # Always create a fresh private local temp tree, never use the input snapshot as output.
        stage = Path(tempfile.mkdtemp(prefix="flygram-verified-blobs-", dir="/tmp"))
    read_total = 0
    size_counts = Counter(inventory[key]["size"] for key in remaining)

    def known_sizes():
        return size_counts.keys()

    def candidate(data, source):
        nonlocal read_total
        if data is None:
            return
        read_total += len(data)
        if read_total > BLOCK_BUDGET:
            raise ValueError("Candidate-byte budget exhausted; narrow the input")
        key = sha256(data).hexdigest()
        if key not in remaining or len(data) != inventory[key]["size"]:
            return
        if stage is not None:
            stage_exact(stage, key, data)
        remaining.remove(key)
        size_counts[len(data)] -= 1
        if size_counts[len(data)] == 0:
            del size_counts[len(data)]
        status[key] = "staged" if stage else "match"
        inventory[key]["source"] = source

    # A mounted snapshot may contain private media: probe only the selected indexed keys.
    for root in args.trusted_snapshot:
        fd = open_beneath(root, (), directory=True)
        os.close(fd)
        for key in sorted(remaining):
            for parts in (blob_parts(key), (key,)):
                try:
                    candidate(read_regular(root, parts, {inventory[key]["size"]}), "trusted-snapshot")
                except (FileNotFoundError, NotADirectoryError):
                    continue
                if key not in remaining:
                    break

    # Explicit paths are public, provenance-reviewed indexed artwork, not arbitrary user uploads.
    for path in args.asset:
        candidate(read_regular(path.parent, (path.name,), known_sizes()), "curated-asset")
    for path in args.trusted_zip:
        with os.fdopen(open_beneath(path.parent, (path.name,)), "rb") as src:
            info = os.fstat(src.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > BLOCK_BUDGET:
                raise ValueError("Archive size/type not allowed")
            with ZipFile(src) as archive:
                entries = archive.infolist()
                if len(entries) > MAX_ENTRIES:
                    raise ValueError("Archive member budget exhausted")
                for info in entries:
                    if not remaining:
                        break
                    if safe_member(info) and info.file_size in known_sizes():
                        with archive.open(info) as payload:
                            data = payload.read(info.file_size + 1)
                        if len(data) == info.file_size:
                            candidate(data, "curated-archive")

    # Re-encoding an existing authorized animation is only a candidate, never a substitute.
    # Exact gzip output may differ from the uploader's bytes; that remains unresolved.
    for path in args.animation_json:
        with os.fdopen(open_beneath(path.parent, (path.name,)), "rb") as src:
            f = os.fstat(src.fileno())
            if not stat.S_ISREG(f.st_mode) or not 0 < f.st_size <= MAX_BLOB:
                raise ValueError("Animation JSON size/type not allowed")
            raw = src.read(MAX_BLOB + 1)
        if len(raw) > MAX_BLOB:
            raise ValueError("Animation JSON exceeded size limit")
        obj = json.loads(raw)
        if not isinstance(obj, dict) or not isinstance(obj.get("layers"), list):
            raise ValueError("Expected a Lottie animation JSON object")
        for level in (6, 9):
            data = gzip.compress(raw, compresslevel=level, mtime=0)
            if len(data) in known_sizes():
                candidate(data, "exact-gzip-candidate")

    rows = [{"object_key": key, "sha256": key, "size": row["size"], "roles": sorted(row["roles"]),
             "status": status[key], **({"source": row["source"]} if "source" in row else {})}
            for key, row in sorted(inventory.items())]
    print(json.dumps({"stage": str(stage) if stage else None, "rows": rows}, indent=2))
    return 2 if any(row["status"] in {"missing", "unprobed", "conflict"} for row in rows) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--blob-root", type=Path, help="Probe this offline snapshot read-only")
    for option in ("--trusted-snapshot", "--asset", "--trusted-zip", "--animation-json"):
        parser.add_argument(option, action="append", default=[], type=Path)
    parser.add_argument("--stage", action="store_true", help="Stage verified matches only in a new private /tmp directory")
    args = parser.parse_args()
    try:
        return scan(args)
    except (TypeError, ValueError, OSError, KeyError, BadZipFile) as exc:
        print("Preflight failed; do not use this staging attempt:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
