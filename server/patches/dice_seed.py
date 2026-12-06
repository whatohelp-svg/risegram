"""Generate original animation assets for the RiseGram dice sets.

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


def slot_documents():
    # 0 preview; 1 back; 2 front; then jackpot, seven, bar, berries, lemon and spin for each reel.
    yield [case(), *[reel(x, "seven") for x in REELS], panel()]
    yield [panel()]
    yield [case()]
    for x in REELS:
        for value in ("jackpot", "seven", "bar", "berries", "lemon", None):
            yield [reel(x, value)]


PIPS = (
    (), ((0, 0),), ((-85, -85), (85, 85)), ((-85, -85), (0, 0), (85, 85)),
    ((-85, -85), (85, -85), (-85, 85), (85, 85)),
    ((-85, -85), (85, -85), (0, 0), (-85, 85), (85, 85)),
    ((-85, -85), (85, -85), (-85, 0), (85, 0), (-85, 85), (85, 85)),
)


def sport_scene(name, value):
    marks = [oval(256 + (i - (value - 1) / 2) * 37, 434, 18, 18, "deecff") for i in range(value)]
    if name == "Normal":
        return [], [*[oval(x, y, 39, 39, "263053") for x, y in PIPS[value or 1]],
                    rect(0, 0, 288, 288, 57, "eef3ff")]
    if name == "Dart":
        target = [oval(256, 235, size, size, tint) for size, tint in (
            (41, "f7e6ff"), (99, "8957df"), (161, "f7e6ff"), (231, "8957df"), (305, "f7e6ff"))]
        return marks + target, [path([[-27, 31], [-12, 33], [39, -26], [24, -29]], "243054"),
                                path([[16, -15], [43, -15], [43, -39]], "52dbcb")]
    if name == "Bowling":
        pins = []
        for i in range(6):
            x = 145 + 45 * i
            if value and i < value:
                pins.append(rect(x, 307 + (i % 2) * 20, 45, 16, 7, "f3eafc"))
            else:
                pins.extend([rect(x, 221, 20, 12, 3, "fa668b"), oval(x, 242, 24, 105, "f3eafc")])
        return marks + pins + [rect(256, 353, 355, 61, 23, "33446f")], [
            oval(-14, -18, 9, 9, "faf2ff"), oval(1, -23, 9, 9, "faf2ff"), oval(8, -7, 9, 9, "faf2ff"),
            oval(0, 0, 77, 77, "a16af2")]
    if name == "Basketball":
        hoop = [rect(256, 254, 242, 18, 9, "f68b62"), rect(256, 205, 278, 101, 21, "6b78aa")]
        return marks + hoop, [rect(0, 0, 6, 89, 3, "6b3b4b"), rect(0, 0, 89, 6, 3, "6b3b4b"),
                             oval(0, 0, 92, 92, "f8a055")]
    goal = [rect(256, 150, 326, 14, 7, "ebf2ff"), rect(100, 247, 14, 194, 7, "ebf2ff"),
            rect(412, 247, 14, 194, 7, "ebf2ff"), rect(256, 330, 340, 22, 8, "476b9b")]
    return marks + goal, [path([[-20, -9], [0, -21], [20, -9], [13, 15], [-13, 15]], "263053"),
                         oval(0, 0, 92, 92, "f4f6ff")]


def sport_documents(name, maximum):
    for value in range(maximum + 1):
        backdrop, ball = sport_scene(name, value)
        final = [256, 243] if name == "Normal" else [127 + 43 * (value or 3), 276 + (value % 2) * 28]
        if name == "Dart":
            final = [256 + (maximum - value) * 18, 235 + (maximum - value) * 11]
        if name == "Bowling":
            final = [285 + value * 12, 303]
        if value:
            points = [(0, [256, 363]), (15, [final[0], final[1] - 50]), (36, final), (FRAMES, final)]
        else:
            points = [(frame, [256, 236 + (20 if index % 2 else -20)])
                      for index, frame in enumerate(range(0, FRAMES + 1, 15))]
        flying = layer("Result" if value else "Throw", ball)
        flying["ks"]["p"] = motion(points)
        yield [flying, layer("Game", backdrop)] if backdrop else [flying]


def export_set(root, name, emoji, set_id, animations):
    directory = root / "telegram_default_stickers_export" / ("DefaultSet_Dice_" + name)
    stickers = directory / "stickers"
    stickers.mkdir(parents=True, exist_ok=True)
    preview = None
    if name == "Casino":
        preview = Image.new("RGB", (128, 128), "#101625")
        draw = ImageDraw.Draw(preview)
        draw.rounded_rectangle((16, 41, 112, 91), 10, fill="#49d5c8")
        for x in (37, 64, 91):
            draw.rounded_rectangle((x-11, 51, x+11, 80), 5, fill="#1e2a42")
            draw.polygon([(x-6, 59), (x+6, 59), (x+6, 62), (x, 73), (x-4, 73), (x+2, 62), (x-6, 62)], fill="#b6a0ff")
    manifest = []
    for index, layers in enumerate(animations):
        doc_id = set_id + index + 1
        animation = {"v": "5.7.4", "fr": 60, "ip": 0, "op": FRAMES, "w": SIZE, "h": SIZE, "ddd": 0,
                     "tgs": 1, "assets": [], "layers": [{"ind": i, **entry} for i, entry in enumerate(layers, 1)]}
        content = gzip.compress(json.dumps(animation, separators=(",", ":")).encode(), mtime=0)
        digest = hashlib.sha256(content).hexdigest()
        (stickers / f"{doc_id}.tgs").write_bytes(content)
        thumbs = []
        if preview is not None and index == 0:
            thumb = stickers / f"{doc_id}_thumb1_PhotoSize_typem.jpg"
            preview.save(thumb, quality=88)
            thumbs.append({"_": "PhotoSize", "type": "m", "w": 128, "h": 128, "size": thumb.stat().st_size})
        manifest.append({"id": doc_id, "access_hash": int(digest[:15], 16), "file_reference": digest[:32],
                         "date": "2026-12-06T00:00:00Z", "mime_type": "application/x-tgsticker", "size": len(content),
                         "attributes": [{"_": "DocumentAttributeImageSize", "w": SIZE, "h": SIZE},
                                        {"_": "DocumentAttributeSticker", "alt": emoji,
                                         "stickerset": {"id": set_id, "access_hash": set_id + 100}}],
                         "thumbs": thumbs})
    pack = {"emoticon": emoji, "documents": [item["id"] for item in manifest]}
    set_hash = int(hashlib.sha256(json.dumps(manifest).encode()).hexdigest()[:7], 16)
    sticker_set = {"id": set_id, "access_hash": set_id + 100, "title": f"RiseGram {name}",
                   "short_name": "RiseGramDice" + name, "count": len(manifest), "hash": set_hash,
                   "thumb_document_id": manifest[0]["id"], "packs": [pack]}
    (directory / "set_info.json").write_text(json.dumps({"result": {"set": sticker_set, "packs": [pack], "documents": manifest}}))
    print(f"Prepared {len(manifest)} RiseGram {name} animation documents")


def main(root):
    export_set(root, "Casino", EMOJI, SET_ID, slot_documents())
    for index, (name, emoji, sides) in enumerate((
        ("Normal", "\U0001f3b2", 6), ("Dart", "\U0001f3af", 6), ("Basketball", "\U0001f3c0", 5),
        ("Football", "\u26bd", 5), ("Bowling", "\U0001f3b3", 6),
    ), 1):
        export_set(root, name, emoji, SET_ID + index * 1000, sport_documents(name, sides))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
