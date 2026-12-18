import gzip
import json
import unittest
from collections import Counter

from collectible_pools import pool_material
from native_drops import ASSETS, asset


class HorsePoolTest(unittest.IsolatedAsyncioTestCase):
    async def test_offline_catalog(self):
        path, upgrade = ASSETS["hoarsehorse"]
        self.assertTrue(upgrade)
        original = await asset(None, path)
        fields, files = await pool_material(None, "hoarsehorse")
        self.assertEqual(len(fields["backdrops"]), 80)
        self.assertEqual(len(fields["patterns"]), 200)
        self.assertEqual(len(fields["models"]), 117)
        tiers = Counter(row.get("rarity_kind") for row in fields["models"])
        self.assertEqual(tiers[None], 49)
        self.assertEqual(set(tiers) - {None}, {"uncommon", "rare", "epic", "legendary"})
        keys = {row["file_key"] for key in ("models", "patterns") for row in fields[key]}
        self.assertEqual(keys, set(files))
        for data in [original, *files.values()]:
            self.assertLessEqual(len(data), 512 * 1024)
            animation = json.loads(gzip.decompress(data))
            self.assertTrue(animation["layers"])
            self.assertGreater(animation["op"], animation.get("ip", 0))
