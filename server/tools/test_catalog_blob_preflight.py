import gzip
from hashlib import sha256
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo

TOOL = Path(sys.argv[1])

def row(payload, *roles):
    d = sha256(payload).hexdigest()
    return dict(object_key=d, sha256=d, size=len(payload), backend="localfs", roles=list(roles))

def path(root, key):
    return root / key[:2] / key[2:4] / key

def put(root, key, data):
    obj = path(root, key)
    obj.parent.mkdir(parents=True, exist_ok=True)
    obj.write_bytes(data)
    return obj

def run(m, *args, expected):
    proc = subprocess.run([sys.executable, TOOL, m, *args], capture_output=True, text=True)
    assert proc.returncode == expected, (proc.returncode, proc.stdout, proc.stderr)
    return json.loads(proc.stdout) if proc.stdout else None

with tempfile.TemporaryDirectory(prefix="flygram-blob-test-") as tmp:
    root = Path(tmp)
    observed = root / "working"; observed.mkdir()
    backup = root / "backup"; backup.mkdir()
    tgs_json = b'{"layers": [], "version": "5"}'
    (root / "animation.json").write_bytes(tgs_json)
    base, model, pattern, conflict, missing, archive_trap = (b"base-gift", b"model-data",
        gzip.compress(tgs_json, compresslevel=9, mtime=0), b"present-conflict", b"no-copy",
        b"zip link and escape")
    items = [row(base, "base"), row(model, "model"), row(pattern, "pattern"),
             row(conflict, "model"), row(missing, "pattern"), row(archive_trap, "base")]
    k = [r["object_key"] for r in items]
    manifest = root / "inventory.json"
    manifest.write_text(json.dumps(items))
    put(backup, k[0], base)
    bad_dest = put(observed, k[3], b"X" * len(conflict))
    archive = root / "models.zip"
    with ZipFile(archive, "w") as z:
        z.writestr("safe/other.tgs", b"X" * len(model))
        z.writestr("safe/model.tgs", model)
        z.writestr("../fake.tgs", archive_trap)
        link = ZipInfo("pointer.tgs")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, archive_trap)
    report = run(manifest, "--blob-root", observed, "--trusted-snapshot", backup,
        "--trusted-zip", archive, "--animation-json", root / "animation.json", expected=2)
    results = {r["object_key"]: (r["status"], r.get("source")) for r in report["rows"]}
    assert report["stage"] is None
    assert [results[d] for d in k] == [("match","trusted-snapshot"),("match","curated-archive"),
        ("match","exact-gzip-candidate"),("conflict",None),("missing",None),("missing",None)]
    report = run(manifest, "--blob-root", observed, "--trusted-snapshot", backup,
        "--trusted-zip", archive, "--animation-json", root / "animation.json", "--stage", expected=2)
    stage = Path(report["stage"])
    try:
        assert len([p for p in stage.rglob("*") if p.is_file()]) == 3
        assert [path(stage, key).read_bytes() for key in k[:3]] == [base, model, pattern]
        assert not path(observed, k[0]).exists() and bad_dest.read_bytes() == b"X" * len(conflict)
    finally:
        import shutil
        shutil.rmtree(stage)
    path(observed, k[0]).parent.mkdir(parents=True, exist_ok=True)
    path(observed, k[0]).symlink_to(path(backup, k[0]))
    report = run(manifest, "--blob-root", observed, "--trusted-snapshot", backup, expected=2)
    assert [r for r in report["rows"] if r["object_key"] == k[0]][0]["status"] == "conflict"
    items[0]["object_key"] = "../would-escape"
    manifest.write_text(json.dumps(items))
    assert run(manifest, "--blob-root", observed, "--stage", expected=1) is None

print("Synthetic native base/model/pattern restoration: dry-run, exact bytes, no overwrite, symlink/ZIP traversal rejection, and path validation passed.")
