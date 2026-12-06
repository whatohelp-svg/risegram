"""Generate RiseGram's original 21-layer casino sticker set.

Android's existing dice renderer composites these documents in a fixed order.
Each reel uses the same 512-pixel canvas, with its art confined to its window.
"""
import gzip
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

EMOJI = "\U0001f3b0"
SET_ID = 8861000000000000000
SIZE = 512
FRAMES = 120
REELS = (154, 256, 358)


def prop(value):
    return {"a": 0, "k": value}


def motion(values):
    frames = [{"t": frame, "s": value, "e": next_value, "i": {"x": .67, "y": 1}, "o": {"x": .33, "y": 0}}
              for (frame, value), (_, next_value) in zip(values, values[1:])]
    return {"a": 1, "k": frames + [{"t": values[-1][0], "s": values[-1][1]}]}


def transform(position, scale=(100, 100), opacity=100):
    return {"p": prop(position), "a": prop([0, 0]), "s": scale if isinstance(scale, dict) else prop(scale),
            "r": prop(0), "o": prop(opacity), "sk": prop(0), "sa": prop(0)}


def color(hex_rgb):
    return [int(hex_rgb[i:i+2], 16) / 255 for i in (0, 2, 4)] + [1]


def shape(item, tint):
    return {"ty": "gr", "it": [item, {"ty": "fl", "c": prop(color(tint)), "o": prop(100), "r": 1},
                               {"ty": "tr", **transform([0, 0])}]}


def rect(x, y, w, h, radius, tint):
    return shape({"ty": "rc", "p": prop([x, y]), "s": prop([w, h]), "r": prop(radius)}, tint)


def oval(x, y, w, h, tint):
    return shape({"ty": "el", "p": prop([x, y]), "s": prop([w, h])}, tint)


def path(vertices, tint):
    zeros = [[0, 0]] * len(vertices)
    return shape({"ty": "sh", "ks": prop({"v": vertices, "i": zeros, "o": zeros, "c": True})}, tint)


def layer(name, items, position=(0, 0), scale=(100, 100), opacity=100):
    return {"ty": 4, "nm": name, "ddd": 0, "sr": 1, "bm": 0, "ip": 0, "op": FRAMES, "st": 0,
            "ks": transform(position, scale, opacity), "shapes": items}


def panel():
    return layer("Reel window", [
        rect(256, 260, 354, 158, 36, "101625"),
        *[rect(x, 260, 94, 110, 16, "1e2a42") for x in REELS],
    ])


def case():
    return layer("Frame", [
        rect(256, 169, 373, 39, 19, "49d5c8"),
        rect(256, 349, 373, 36, 18, "28518c"),
        rect(76, 258, 30, 173, 15, "56b9cf"),
        rect(436, 258, 30, 173, 15, "56b9cf"),
        *[oval(x, 169, 10, 10, "d3fff8") for x in (219, 256, 293)],
        rect(256, 391, 150, 25, 12, "203e6a"),
    ])


def symbol(value):
    if value in ("seven", "jackpot"):
        tint = "ffd270" if value == "jackpot" else "b6a0ff"
        return [path([[-28, -27], [28, -27], [28, -13], [-4, 30],
                      [-25, 30], [9, -12], [-28, -12]], tint)]
    if value == "bar":
        return [rect(0, y, w, 12, 6, "71dcf3") for y, w in ((-21, 48), (0, 60), (21, 48))]
    if value == "berries":
        return [path([[-18, 1], [4, -28], [26, 0], [21, 7], [4, -14], [-12, 6]], "70d3a1"),
                oval(-17, 13, 32, 32, "f56591"), oval(17, 13, 32, 32, "ff8bc2")]
    return [oval(0, 6, 54, 42, "ffd270"), oval(10, -23, 26, 12, "78ddaf")]


def reel(x, value=None):
    if value is None:
        travel = motion([(t, [x, 247 if lane % 2 == 0 else 273]) for lane, t in enumerate(range(0, FRAMES + 1, 12))])
        blurred = [rect(0, y, w, 6, 3, "85c8ef") for y, w in ((-21, 43), (0, 59), (21, 43))]
        result = layer("Spinning reel", blurred)
        result["ks"]["p"] = travel
        return result
    scale = motion([(0, [46, 46]), (17, [112, 112]), (28, [100, 100]), (FRAMES, [100, 100])])
    return layer("Reel result", symbol(value), (x, 260), scale)


def documents():
    # 0 preview; 1 back; 2 front; then jackpot, seven, bar, berries, lemon and spin for each reel.
    yield [case(), *[reel(x, "seven") for x in REELS], panel()]
    yield [panel()]
    yield [case()]
    for x in REELS:
        for value in ("jackpot", "seven", "bar", "berries", "lemon", None):
            yield [reel(x, value)]


def main(root):
    directory = root / "telegram_default_stickers_export" / "DefaultSet_Dice_Casino"
    stickers = directory / "stickers"
    stickers.mkdir(parents=True, exist_ok=True)
    preview = Image.new("RGB", (128, 128), "#101625")
    draw = ImageDraw.Draw(preview)
    draw.rounded_rectangle((16, 41, 112, 91), 10, fill="#49d5c8")
    for x in (37, 64, 91):
        draw.rounded_rectangle((x-11, 51, x+11, 80), 5, fill="#1e2a42")
        draw.polygon([(x-6, 59), (x+6, 59), (x+6, 62), (x, 73), (x-4, 73), (x+2, 62), (x-6, 62)], fill="#b6a0ff")
    manifest = []
    for index, layers in enumerate(documents()):
        doc_id = SET_ID + index + 1
        animation = {"v": "5.7.4", "fr": 60, "ip": 0, "op": FRAMES, "w": SIZE, "h": SIZE, "ddd": 0,
                     "tgs": 1, "assets": [], "layers": [{"ind": i, **entry} for i, entry in enumerate(layers, 1)]}
        content = gzip.compress(json.dumps(animation, separators=(",", ":")).encode(), mtime=0)
        digest = hashlib.sha256(content).hexdigest()
        (stickers / f"{doc_id}.tgs").write_bytes(content)
        thumb = stickers / f"{doc_id}_thumb1_PhotoSize_typem.jpg"
        preview.save(thumb, quality=88)
        manifest.append({"id": doc_id, "access_hash": int(digest[:15], 16), "file_reference": digest[:32],
                         "date": "2026-12-06T00:00:00Z", "mime_type": "application/x-tgsticker", "size": len(content),
                         "attributes": [{"_": "DocumentAttributeImageSize", "w": SIZE, "h": SIZE},
                                        {"_": "DocumentAttributeSticker", "alt": EMOJI,
                                         "stickerset": {"id": SET_ID, "access_hash": SET_ID + 100}}],
                         "thumbs": [{"_": "PhotoSize", "type": "m", "w": 128, "h": 128, "size": thumb.stat().st_size}]})
    assert len(manifest) == 21
    pack = {"emoticon": EMOJI, "documents": [item["id"] for item in manifest]}
    set_hash = int(hashlib.sha256(json.dumps(manifest).encode()).hexdigest()[:7], 16)
    sticker_set = {"id": SET_ID, "access_hash": SET_ID + 100, "title": "RiseGram Slots",
                   "short_name": "RiseGramSlots", "count": len(manifest), "hash": set_hash,
                   "thumb_document_id": manifest[0]["id"], "packs": [pack]}
    (directory / "set_info.json").write_text(json.dumps({"result": {"set": sticker_set, "packs": [pack], "documents": manifest}}))
    print("Prepared 21 RiseGram slot animation documents")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
