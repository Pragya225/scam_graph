import unittest
from collections import Counter
from dataclasses import replace

from core.graph import Graph
from world.generate import generate


class GraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.key = generate(7)
        cls.graph = Graph.build(cls.records)

    def test_decoy_hubs_are_blocked(self):
        reasons = Counter()
        for ind in self.graph.indicators():
            reason = self.graph.blocked_reason(ind)
            if reason and reason != "context only":
                reasons[(ind.type, reason.split()[0])] += 1
        self.assertGreaterEqual(reasons[("ip", "shared")], 1)       # hosting
        self.assertGreaterEqual(reasons[("upi", "shared")], 1)      # gateway
        self.assertGreaterEqual(reasons[("cert", "wildcard")], 1)

    def test_every_edge_has_evidence(self):
        ids = {r.record_id for r in self.records}
        for edge in self.graph.edges.values():
            self.assertTrue(edge.record_ids)
            self.assertLessEqual(edge.record_ids, ids)

    def test_page_text_changes_nothing(self):
        silent = [replace(r, page_text="") for r in self.records]
        self.assertEqual(Graph.build(silent).edges, self.graph.edges)

    def test_nothing_skipped_in_generated_world(self):
        self.assertEqual(self.graph.skipped, [])


if __name__ == "__main__":
    unittest.main()