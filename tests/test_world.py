import re
import unittest

import rulebook
from world.generate import campaign_indicator_count, generate


def sites_per_value(records, field):
    sites = {}
    for r in records:
        if field in r.fields and "domain" in r.fields:
            sites.setdefault(r.fields[field], set()).add(r.fields["domain"])
    return sites


class WorldTest(unittest.TestCase):
    def test_same_seed_same_world(self):
        self.assertEqual(generate(3), generate(3))
        self.assertNotEqual(generate(3)[0], generate(4)[0])

    def test_enough_campaign_indicators(self):
        for profile in ("standard", "hard"):
            for seed in range(1, 21):
                with self.subTest(profile=profile, seed=seed):
                    _, key = generate(seed, profile)
                    self.assertGreaterEqual(campaign_indicator_count(key), 300)

    def test_only_fictional_values(self):
        records, _ = generate(1)
        for r in records:
            f = r.fields
            self.assertTrue(f.get("domain", ".example").endswith(".example"))
            self.assertTrue(f.get("payee_upi", "@examplebank")
                            .endswith("@examplebank"))
            self.assertRegex(f.get("phone", "5000000000"), r"^5\d{9}$")
            self.assertTrue(re.match(r"(192\.0\.2|198\.51\.100|203\.0\.113)\.",
                                     f.get("ip", "192.0.2.1")))

    def test_hub_limits_hold_as_designed(self):
        """Only the planted shared kinds may exceed a hub limit."""
        for seed in range(1, 11):
            records, key = generate(seed)
            for field, rule in rulebook.RULES.items():
                if rule.hub_limit is None:
                    continue
                for value, sites in sites_per_value(records, field).items():
                    if len(sites) > rule.hub_limit:
                        benign = [s for s in sites
                                  if key["labels"]["domain:" + s] == "benign"]
                        with self.subTest(seed=seed, field=field):
                            self.assertTrue(benign, f"{value} is a campaign hub")


if __name__ == "__main__":
    unittest.main()