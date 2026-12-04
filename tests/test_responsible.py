import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL_FILES = [p for p in ROOT.rglob("*.py")
              if p.relative_to(ROOT).parts[0] not in ("tests", ".venv")]
NETWORK = re.compile(
    r"^\s*(?:import|from)\s+(socket|ssl|http(?!\.server\b)|"
    r"urllib(?!\.parse\b)|requests|httpx|ftplib|smtplib)\b", re.MULTILINE)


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


if __name__ == "__main__":
    unittest.main()