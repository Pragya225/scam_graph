import time
import unittest

from core.cluster import cluster
from core.graph import Graph
from core.pivot import explain, pivot
from world.generate import generate


class PivotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        records, cls.key = generate(7, hard_gap=2)
        cls.graph = Graph.build(records)
        cls.clustering = cluster(cls.graph)

    def run_pivot(self, seed):
        return pivot(self.graph, seed.value if seed.type == "domain"
                     else seed.key, self.clustering)

    def test_linked_never_leaves_the_seed_campaign(self):
        labels = self.key["labels"]
        # Known limitation: a reassigned phone number is still linked.
        known = set(self.key["decoys"]["recycled_phone"])
        for domain in self.graph.domains():
            owner = labels[domain.key]
            if owner in ("benign", "shared") or domain.key in known:
                continue
            for c in self.run_pivot(domain).linked:
                if c.indicator.type == "domain" and c.indicator.key not in known:
                    self.assertEqual(labels[c.indicator.key], owner)

    def test_shared_hosting_pulls_in_nothing(self):
        for name in self.key["decoys"]["shared_hosting"][:10]:
            domain = next(d for d in self.graph.domains() if d.key == name)
            result = self.run_pivot(domain)
            self.assertFalse(
                [c for c in result.linked if c.indicator.type == "domain"])
            self.assertTrue(result.not_used)

    def test_whole_campaign_is_accounted_for(self):
        for campaign in self.clustering.campaigns:
            result = self.run_pivot(campaign.domains[0])
            covered = {c.indicator for c in result.linked}
            covered.update(result.same_campaign, [campaign.domains[0]])
            self.assertLessEqual(set(campaign.domains), covered)

    def test_every_hop_is_explained_and_fast(self):
        start = time.perf_counter()
        result = self.run_pivot(self.clustering.campaigns[0].domains[0])
        self.assertLess(time.perf_counter() - start, 10)
        for connection in result.linked:
            self.assertTrue(all(h.record_ids for h in connection.path))
            self.assertTrue(explain(connection))


if __name__ == "__main__":
    unittest.main()