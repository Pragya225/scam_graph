import unittest
from datetime import date, timedelta

from core.cluster import cluster
from core.graph import Graph
from core.models import Record
from world.generate import generate

WEAK = {"kit": ("kit_hash", "kit1"), "ip": ("ip", "192.0.2.1"),
        "ns": ("nameserver", "ns1.dns.example"),
        "sender": ("sender_id", "ZZ-AAAAAA")}


def two_waves(shared, gap=2):
    """Two identity-linked waves that have only `shared` in common."""
    records = []
    for wave, start in ((1, date(2026, 9, 1)),
                        (2, date(2026, 9, 11) + timedelta(days=gap))):
        for i in range(3):
            fields = {"domain": f"w{wave}d{i}.example",
                      "payee_upi": f"pay.{wave}@examplebank"}
            fields.update(WEAK[name] for name in shared)
            records.append(Record(f"R{wave}{i}", "page", start,
                                  start + timedelta(days=10), fields))
    return cluster(Graph.build(records))


class MergeRuleTest(unittest.TestCase):
    def test_kit_ip_and_sender_merge(self):
        result = two_waves(("kit", "ip", "sender"))
        self.assertEqual(len(result.campaigns), 1)
        self.assertLess(result.merges[0].score, 0.90)  # below a direct UPI

    def test_insufficient_evidence_stays_separate(self):
        for shared in (("kit",), ("kit", "ip"), ("ip", "ns")):
            with self.subTest(shared=shared):
                self.assertEqual(len(two_waves(shared).campaigns), 2)

    def test_long_gap_stays_separate(self):
        result = two_waves(("kit", "ip", "sender"), gap=30)
        self.assertEqual(len(result.campaigns), 2)


class WorldClusterTest(unittest.TestCase):
    def test_hard_rotation_is_reconnected(self):
        records, _ = generate(7, hard_gap=2)
        result = cluster(Graph.build(records))
        self.assertEqual(len(result.campaigns), 5)   # 4 + the older gang
        self.assertTrue(any(m.step == "merge" for m in result.merges))

    def test_earlier_tenant_stays_separate(self):
        records, key = generate(7)
        result = cluster(Graph.build(records))
        for campaign in result.campaigns:
            owners = {key["labels"][d.key] for d in campaign.domains}
            self.assertFalse("earlier_gang" in owners and len(owners) > 1)


if __name__ == "__main__":
    unittest.main()