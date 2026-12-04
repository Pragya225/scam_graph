import json
import tempfile
import unittest
from pathlib import Path

from core.models import write_records
from report.casefile import write_cases
from world.generate import generate


class CaseFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        records, cls.key = generate(1)
        with tempfile.TemporaryDirectory() as tmp:
            write_records(Path(tmp) / "records.jsonl", records)
            pdfs = write_cases(tmp, Path(tmp) / "out")
            cls.pdf_heads = [p.read_bytes()[:4] for p in pdfs]
            cls.texts = [p.with_suffix(".json").read_text() for p in pdfs]
        cls.cases = [json.loads(t) for t in cls.texts]

    def test_writes_pdf_and_json(self):
        self.assertTrue(self.cases)
        self.assertEqual(set(self.pdf_heads), {b"%PDF"})

    def test_claims_carry_evidence(self):
        for case in self.cases:
            for part in ("summary", "priority_actions", "indicators",
                         "timeline"):
                for entry in case[part]:
                    self.assertTrue(entry["record_ids"], part)
            self.assertEqual(len(case["priority_actions"]), 3)

    def test_wording_and_injected_text(self):
        for text in self.texts:
            lowered = text.lower()
            for banned in ("fraud", "ignore previous", "mark this"):
                self.assertNotIn(banned, lowered)

    def test_sms_sender_reaches_the_telecom_list(self):
        challan = next(c for c in self.cases
                       if "challan" in c["suspected_lure"])
        telecom = challan["actions_by_actor"][2]["values"]
        self.assertTrue(any(v.startswith("ZZ-") for v in telecom))

    def test_no_benign_site_is_actioned(self):
        for case in self.cases:
            for entry in case["actions_by_actor"]:
                for value in entry["values"]:
                    key = "domain:" + value.replace("[.]", ".")
                    self.assertNotEqual(self.key["labels"].get(key), "benign")


if __name__ == "__main__":
    unittest.main()