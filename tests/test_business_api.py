import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import cli
import server
from core.business import load_samples
from world.generate import write_world


def call(base, path, body=None, raw=None):
    """Return (status, parsed JSON) for a GET or a POST."""
    data = raw if raw is not None else (
        json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(
        base + path, data=data,
        headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        write_world(cls.tmp.name, 1)
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server.make_handler(server.App(cls.tmp.name)))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.samples = {s["id"]: s["text"] for s in load_samples(cls.tmp.name)}

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def test_check_returns_the_report(self):
        code, report = call(self.base, "/api/business/check",
                            {"query": self.samples["D05"]})
        self.assertEqual(code, 200)
        self.assertEqual(report["verdict"], "Likely impersonation")
        self.assertEqual(report["business"]["id"], "BZ01")

    def test_ambiguous_name_then_choice(self):
        code, report = call(self.base, "/api/business/check",
                            {"query": "Sunrise Traders Pvt Ltd"})
        self.assertEqual((code, report["match_status"]), (200, "ambiguous"))
        code, report = call(self.base, "/api/business/check", {
            "query": "Sunrise Traders Pvt Ltd", "choose": "BZ04"})
        self.assertEqual(report["business"]["city"], "Jaipur")

    def test_bad_requests_are_refused_cleanly(self):
        path = "/api/business/check"
        self.assertEqual(call(self.base, path, raw=b"not json")[0], 400)
        self.assertEqual(call(self.base, path, {"query": 5})[0], 400)
        self.assertEqual(call(self.base, path, {"query": "  "})[0], 400)
        self.assertEqual(call(self.base, path, {
            "query": "Nimbus Bank", "choose": "BZ99"})[0], 400)
        self.assertEqual(call(self.base, path, {"query": "x" * 20000})[0], 413)
        self.assertEqual(call(self.base, "/api/nothing", {"query": "x"})[0],
                         404)

    def test_samples_and_static_pages_still_work(self):
        code, data = call(self.base, "/api/business/samples")
        self.assertEqual((code, len(data["samples"])), (200, 13))
        self.assertEqual(call(self.base, "/api/campaigns")[0], 200)

    def test_server_still_starts_on_a_world_without_business_data(self):
        with tempfile.TemporaryDirectory() as folder:
            write_world(folder, 1)
            for name in ("businesses.json", "business_samples.json",
                         "business_key.json"):
                (Path(folder) / name).unlink()
            app = server.App(folder)
            with self.assertRaises(KeyError):
                app.business_check("Nimbus Bank")
            self.assertTrue(app.campaigns()["campaigns"])


class CliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        write_world(cls.tmp.name, 1)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["--world", self.tmp.name, *args])
        return out.getvalue()

    def test_text_report_shows_verdict_and_evidence(self):
        text = self.run_cli("business", "--sample", "D05")
        self.assertIn("VERDICT: Likely impersonation", text)
        self.assertIn("EV-RGL-BZ01", text)
        self.assertNotIn("fraud", text.lower())

    def test_json_report(self):
        data = json.loads(self.run_cli("business", "Nimbus Bank", "--json"))
        self.assertEqual(data["business"]["id"], "BZ02")

    def test_ambiguous_name_tells_how_to_choose(self):
        text = self.run_cli("business", "Sunrise Traders Pvt Ltd")
        self.assertIn("--choose", text)
        text = self.run_cli("business", "Sunrise Traders Pvt Ltd",
                            "--choose", "BZ05")
        self.assertIn("Surat", text)

    def test_errors_exit_cleanly(self):
        for args in (("business",), ("business", "--sample", "D99"),
                     ("business", "Nimbus Bank", "--choose", "BZ99")):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.run_cli(*args)

    def test_reports_are_written_for_every_sample(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = cli.write_business_reports(self.tmp.name, folder)
            self.assertEqual(len(paths), 13)
            first = json.loads(paths[0].read_text("utf-8"))
            self.assertIn("sample", first)


if __name__ == "__main__":
    unittest.main()