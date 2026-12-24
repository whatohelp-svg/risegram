"""Complete native gift upgrade pools, with the source probabilities in permille."""
import asyncio
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).parent / "data/pools"
CDN = "https://cdn.changes.tg/gifts/"
NAMES = {re.sub(r"[^a-z0-9]", "", n.lower()): n for n in json.loads((ROOT / "names.json").read_text()).values()}
CRAFT_TIERS = {"uncommon", "rare", "epic", "legendary"}


def model_metadata(item):
    tier = str(item.get("rarityTier") or "").lower()
    if item.get("crafted") is True or tier in CRAFT_TIERS:
        if tier not in CRAFT_TIERS:
            raise ValueError("Unknown crafted rarity tier: " + str(item.get("name")))
        return {"crafted": True, "rarity_kind": tier, "rarity_permille": 0}
    return {"rarity_permille": int(item["rarityPermille"])}


async def fresh_crafts(session, slug):
    async with session.get("https://api.changes.tg/crafts") as response:
        response.raise_for_status()
        data = await response.json(content_type=None)
        if not isinstance(data.get("gifts"), list):
            raise ValueError("Invalid craft catalog")
        for gift in data["gifts"]:
            if re.sub(r"[^a-z0-9]", "", gift["name"].lower()) == slug:
                return gift["craftedModels"] if gift.get("craftable") else []
        return []


async def pool_material(session, slug, *, archived=False):
    title = NAMES[slug]
    local = ROOT / (title + ".zip")
    # A local archived pool may predate the crafted-only models. Refresh it
    # from the source metadata, and use the current source artwork when needed.
    # The Hoarse Horse snapshot includes the verified craft tiers and animations.
    # Keep that release consistent even if the live feed changes mid-publication.
    bundled = slug == "hoarsehorse" and local.exists()
    crafts = [] if bundled or archived else await fresh_crafts(session, slug)
    if local.exists():
        with zipfile.ZipFile(local) as archive:
            catalog = json.loads(archive.read("catalog.json"))
            files = {name[:-4]: archive.read(name) for name in archive.namelist() if name.endswith(".tgs") and name != "Original.tgs"}
    else:
        limit = asyncio.Semaphore(6)

        async def fetch(path):
            async with limit:
                for variant in dict.fromkeys([path, path.replace("’", "'").replace("\u00a0", " ")]):
                    async with session.get(CDN + quote(variant)) as response:
                        if response.status == 404:
                            continue
                        response.raise_for_status()
                        return await response.read()
                raise ValueError(f"Missing collectible asset {path}")

        catalog = {kind: json.loads(await fetch(f"{kind}/{title}/{kind}.json"))
                   for kind in ("models", "patterns", "backdrops")}
        requests = {f"{kind}{index}": fetch(f"{kind}/{title}/{item['name']}.tgs")
                    for kind in ("models", "patterns") for index, item in enumerate(catalog[kind])}
        files = dict(zip(requests, await asyncio.gather(*requests.values()), strict=True))
    # Exact crafting models and tiers from the live /crafts endpoint.
    # Remove any stale regular entries for models reclassified as crafted.
    if crafts:
        craft_names = {item["name"] for item in crafts}
        ordinary = [(i, item) for i, item in enumerate(catalog["models"])
                    if item["name"] not in craft_names and not model_metadata(item).get("crafted")]
        model_files = {f"models{j}": files[f"models{i}"] for j, (i, _) in enumerate(ordinary)}
        catalog["models"] = [item for _, item in ordinary]
        files = {k: v for k, v in files.items() if not k.startswith("models")}
        files.update(model_files)
        limit = asyncio.Semaphore(6)

        async def crafted_asset(item):
            async with limit:
                url = "https://api.changes.tg/model/" + quote(title, safe="") + "/" + quote(item["name"], safe="") + ".tgs"
                async with session.get(url) as response:
                    response.raise_for_status()
                    data = await response.read()
                    if not data.startswith(b"\x1f\x8b") or len(data) > 512 * 1024:
                        raise ValueError("Invalid crafted animation " + item["name"])
                    return data

        for item, data in zip(crafts, await asyncio.gather(*(crafted_asset(item) for item in crafts)), strict=True):
            files[f"models{len(catalog['models'])}"] = data
            catalog["models"].append(dict(item, crafted=True))
    fields = {}
    for kind in ("models", "patterns", "backdrops"):
        rows = []
        for index, item in enumerate(catalog[kind]):
            row = dict(name=item["name"], sort_order=index)
            row.update(model_metadata(item) if kind == "models" else {"rarity_permille": item["rarityPermille"]})
            if kind == "backdrops":
                row.update(backdrop_id=item.get("backdropId", index), center_color=item["centerColor"],
                           edge_color=item["edgeColor"], pattern_color=item["patternColor"], text_color=item["textColor"])
            else:
                row["file_key"] = f"{kind}{index}"
            rows.append(row)
        fields[kind] = rows
    return fields, files
