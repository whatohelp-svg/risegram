"""Build a read-only, content-addressed fallback from bundled gift assets."""
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile


MAX_ASSET_BYTES = 2 * 1024 * 1024
ASSET_EXTENSIONS = {".tgs", ".webp", ".png", ".jpg", ".jpeg"}


def prepare(source, output):
    output.mkdir(parents=True, exist_ok=True)

    def store(payload):
        if not payload or len(payload) > MAX_ASSET_BYTES:
            return
        digest = sha256(payload).hexdigest()
        (output / digest).write_bytes(payload)

    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() in ASSET_EXTENSIONS and path.stat().st_size <= MAX_ASSET_BYTES:
            store(path.read_bytes())
        elif path.suffix.lower() == ".zip":
            with ZipFile(path) as package:
                for item in package.infolist():
                    if Path(item.filename).suffix.lower() in ASSET_EXTENSIONS and item.file_size <= MAX_ASSET_BYTES:
                        store(package.read(item))


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
