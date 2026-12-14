"""Apply the same RiseGram branding to the portal and the bundled web app."""
import json
from pathlib import Path
import shutil
import sys


def brand(dist: Path, portal: Path):
    icons = {
        "favicon.svg": "risegram-mark.svg",
        "favicon.ico": "favicon.ico",
        "favicon-16x16.png": "risegram-16.png",
        "favicon-32x32.png": "risegram-32.png",
        "apple-touch-icon.png": "risegram-180.png",
        **{f"icon-{size}x{size}.png": f"risegram-{size}.png" for size in (192, 384, 512)},
    }
    for filename, source in icons.items():
        shutil.copyfile(portal / source, dist / filename)

    path = dist / "site.webmanifest"
    manifest = json.loads(path.read_text())
    manifest.update(
        name="RiseGram",
        short_name="RiseGram",
        description="Веб-клиент мессенджера RiseGram.",
    )
    path.write_text(json.dumps(manifest, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    brand(Path(sys.argv[1]), Path(sys.argv[2]))
