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

    def test_short_rotation_with_three_families_merges(self):
        # Scores 0.72 to 0.74: a real rotation that a 0.75 bar used to split.
        for gap in (7, 9):
            with self.subTest(gap=gap):
                result = two_waves(("kit", "ip", "sender"), gap=gap)
                self.assertEqual(len(result.campaigns), 1)


def reused_upi(silence_days):
    """A three-domain campaign, plus one domain on the same UPI ID that was
    active `silence_days` before the campaign began."""
    records = []
    start = date(2026, 9, 1)
    for i in range(3):
        records.append(Record(f"R{i}", "page", start, start + timedelta(10),
                              {"domain": f"c{i}.example",
                               "payee_upi": "pay.1@examplebank"}))
    old_last = start - timedelta(days=silence_days)
    records.append(Record("R9", "page", old_last - timedelta(10), old_last,
                          {"domain": "shop.example",
                           "payee_upi": "pay.1@examplebank"}))
    return cluster(Graph.build(records))


class RecycledIdentityTest(unittest.TestCase):
    def test_value_reused_after_long_silence_is_not_a_link(self):
        result = reused_upi(silence_days=150)
        self.assertEqual(len(result.campaigns), 1)
        self.assertEqual(len(result.campaigns[0].domains), 3)

    def test_value_reused_after_short_pause_still_links(self):
        result = reused_upi(silence_days=60)
        self.assertEqual(len(result.campaigns[0].domains), 4)


class WorldClusterTest(unittest.TestCase):
    def test_recycled_phone_shop_is_left_out(self):
        records, key = generate(1)
        result = cluster(Graph.build(records))
        assigned = {i.key for i in result.assignment}
        for shop in key["decoys"]["recycled_phone"]:
            self.assertNotIn(shop, assigned)

    def test_no_campaign_mixes_owners_or_splits(self):
        for seed in (1, 2, 3, 4, 5):
            with self.subTest(seed=seed):
                records, key = generate(seed)
                result = cluster(Graph.build(records))
                seen = {}
                for campaign in result.campaigns:
                    owners = {key["labels"][d.key] for d in campaign.domains}
                    self.assertEqual(len(owners), 1)
                    owner = owners.pop()
                    self.assertNotIn(owner, seen)
                    seen[owner] = campaign.id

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