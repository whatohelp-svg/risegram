"""Apply the same FlyGram branding to the portal and the bundled web app."""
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

    source_css = Path(__file__).with_name("auth-glass.css")
    shutil.copyfile(source_css, dist / source_css.name)
    index = dist / "index.html"
    page = index.read_text().replace("Telegram Web", "FlyGram Web").replace(
        "Telegram is a cloud-based mobile and desktop messaging app with a focus on security and speed.",
        "Мессенджер FlyGram в браузере. Чаты, подарки и внутренний кошелёк GRAM.",
    )
    head_end = page.find("</head>")
    if head_end == -1:
        raise ValueError("Missing head in bundled web index")
    index.write_text(page[:head_end] + '<link rel="stylesheet" href="./auth-glass.css">\n' + page[head_end:])

    path = dist / "site.webmanifest"
    manifest = json.loads(path.read_text())
    manifest.update(
        name="FlyGram",
        short_name="FlyGram",
        description="Веб-клиент мессенджера FlyGram.",
    )
    path.write_text(json.dumps(manifest, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    brand(Path(sys.argv[1]), Path(sys.argv[2]))
