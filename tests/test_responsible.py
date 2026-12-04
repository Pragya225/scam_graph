import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL_FILES = [p for p in ROOT.rglob("*.py")
              if p.relative_to(ROOT).parts[0] not in ("tests", ".venv")]
NETWORK = re.compile(
    r"^\s*(?:import|from)\s+(socket|ssl|http(?!\.server\b)|"
    r"urllib(?!\.parse\b)|requests|httpx|ftplib|smtplib)\b", re.MULTILINE)

# Only these top-level folders may touch the business key (Part D's truth).
BUSINESS_KEY_FOLDERS = ("eval", "world")


class ResponsibleTest(unittest.TestCase):
    def test_no_network_imports(self):
        for path in TOOL_FILES:
            with self.subTest(path=path.name):
                self.assertIsNone(NETWORK.search(path.read_text("utf-8")))

    def test_only_eval_reads_the_answer_key(self):
        writer = ROOT / "world" / "generate.py"
        for path in TOOL_FILES:
            if path.relative_to(ROOT).parts[0] == "eval" or path == writer:
                continue
            with self.subTest(path=path.name):
                self.assertNotIn("answer_key", path.read_text("utf-8"))

    def test_only_eval_and_world_touch_the_business_key(self):
        for path in TOOL_FILES:
            if path.relative_to(ROOT).parts[0] in BUSINESS_KEY_FOLDERS:
                continue
            with self.subTest(path=path.name):
                self.assertNotIn("business_key", path.read_text("utf-8"))

    def test_business_checker_reads_no_page_text_and_no_generator(self):
        source = (ROOT / "core" / "business.py").read_text("utf-8")
        self.assertNotIn("page_text", source)          # page content is data
        self.assertIsNone(re.search(r"^\s*(?:import|from)\s+(world|eval)\b",
                                    source, re.MULTILINE))


if __name__ == "__main__":
    unittest.main()