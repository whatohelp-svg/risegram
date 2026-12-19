#!/usr/bin/env python3
"""Offline structural QA for pinned Hoarse Horse TGS assets. No import, DB or renderer."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import stat
import sys
from zipfile import ZipFile
import zlib

MAX_TGS = 512 << 10
MAX_LOTTIE = 4 << 20
MAX_ARCHIVE = 24 << 20


def contains_expression(value):
    if isinstance(value, dict):
        return any((k == "x" and isinstance(v, str) and v.strip()) or contains_expression(v)
                   for k, v in value.items())
    return isinstance(value, list) and any(map(contains_expression, value))


def verify_shape(data):
    if not 0 < len(data) <= MAX_TGS:
        raise ValueError("TGS exceeds pinned importer bounds")
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    logical = inflater.decompress(data, MAX_LOTTIE + 1)
    if len(logical) > MAX_LOTTIE or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
        raise ValueError("Expected exactly one bounded gzip member")
    model = json.loads(logical)
    if not isinstance(model, dict) or not model.get("v") or model.get("w") != 512 or model.get("h") != 512:
        raise ValueError("Unexpected animation dimensions/version")
    start, end, frame_rate = (model.get("ip"), model.get("op"), model.get("fr"))
    if not (0 <= start < end and 0 < frame_rate <= 120 and end - start <= frame_rate * 30):
        raise ValueError("Outside pinned timing limits")
    if not isinstance(model.get("layers"), list) or not model["layers"]:
        raise ValueError("Animation has no layers")
    if contains_expression(model) or any(s.get("p") or s.get("u") for s in model.get("assets", [])):
        raise ValueError("Not a self-contained operator-import animation")
    return {"size": len(data), "sha256": sha256(data).hexdigest()}


def read_regular(archive, info, limit):
    kind = stat.S_IFMT(info.external_attr >> 16)
    if info.is_dir() or kind not in (0, stat.S_IFREG) or not 0 < info.file_size <= limit or info.flag_bits & 1:
        raise ValueError("Invalid archive member")
    with archive.open(info) as stream:
        data = stream.read(limit + 1)
    if len(data) != info.file_size:
        raise ValueError("Archive member differs from declared size")
    return data


def verify_bundle(data):
    if not 0 < len(data) <= MAX_ARCHIVE:
        raise ValueError("Unsupported archive size")
    with ZipFile(BytesIO(data)) as bundle:
        infos = bundle.infolist()
        files = {item.filename: item for item in infos}
        if len(infos) != len(files) or len(files) > 1000:
            raise ValueError("Duplicate or unexpected archive members")
        pool = json.loads(read_regular(bundle, files["catalog.json"], 2 << 20))
        expected = {"Original.tgs": "base"}
        roles = {"models": "model", "patterns": "pattern"}
        for kind, role in roles.items():
            rows = pool[kind]
            names = [row["name"] for row in rows]
            if not rows or len(set(names)) != len(rows):
                raise ValueError("Missing or duplicate catalog names")
            expected.update({f"{kind}{i}.tgs": role for i in range(len(rows))})
        if set(files) != set(expected) | {"catalog.json"}:
            raise ValueError("Archive index does not match exact catalog model/pattern file closure")
        counts = Counter()
        errors = Counter()
        rejected = []
        for name, role in expected.items():
            try:
                verify_shape(read_regular(bundle, files[name], MAX_TGS))
            except (ValueError, TypeError, zlib.error) as exc:
                errors[role] += 1
                rejected.append({"member": name, "reason": str(exc)})
            else:
                counts[role] += 1
    result = {"archive_sha256": sha256(data).hexdigest(), "validated": dict(counts),
              "incompatible": dict(errors), "rejected": rejected, "backdrop_metadata": len(pool["backdrops"])}
    if errors:
        raise ValueError(json.dumps(result, sort_keys=True))
    return result


if __name__ == "__main__":
    try:
        with Path(sys.argv[1]).open("rb") as source:
            print(json.dumps(verify_bundle(source.read(MAX_ARCHIVE + 1)), sort_keys=True))
    except (OSError, ValueError, IndexError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
