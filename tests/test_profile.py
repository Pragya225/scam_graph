import unittest

from core.cluster import cluster
from core.graph import Graph
from core.profile import profile_all
from world.generate import generate


class ProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        records, cls.key = generate(1)
        graph = Graph.build(records)
        cls.profiles = profile_all(graph, cluster(graph), records)

    def test_every_item_has_evidence(self):
        for p in self.profiles:
            self.assertTrue(p.lure_record_ids)
            for item in p.items + p.verify:
                self.assertTrue(item.record_ids)

    def test_reassigned_phone_shop_is_not_actionable(self):
        shop = self.key["decoys"]["recycled_phone"][0]
        actionable = {i.indicator.key for p in self.profiles for i in p.items}
        flagged = {w["domain"].key for p in self.profiles for w in p.warnings}
        self.assertNotIn(shop, actionable)
        self.assertEqual(flagged, {shop})


if __name__ == "__main__":
    unittest.main()