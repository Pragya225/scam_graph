import unittest

from core.models import Indicator
from core.normalize import defang, parse_seed


class NormalizeTest(unittest.TestCase):
    def test_seed_types_are_detected(self):
        cases = {
            "hxxps://WWW.Echallan-Pay1[.]example/pay?x=1": ("domain", "echallan-pay1.example"),
            "Pay441@ExampleBank": ("upi", "pay441@examplebank"),
            "+91 50000-12345": ("phone", "5000012345"),
            "@TaskJob_HR": ("channel", "@taskjob_hr"),
            "192.0.2.10": ("ip", "192.0.2.10"),
            "kit:ABC123": ("kit", "abc123"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_seed(text), Indicator(*expected))

    def test_unknown_input_is_rejected(self):
        for text in ("", "hello", "12345"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_seed(text)

    def test_defang(self):
        self.assertEqual(defang(Indicator("domain", "a.example")), "a[.]example")


if __name__ == "__main__":
    unittest.main()