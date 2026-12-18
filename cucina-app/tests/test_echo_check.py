import importlib.machinery
import importlib.util
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

path = str(Path(__file__).resolve().parents[1] / "ops" / "cyberecho-echo-check")
spec = importlib.util.spec_from_loader("echo_check", importlib.machinery.SourceFileLoader("echo_check", path))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)

DATA = {"server_uptime": 5000, "devices": {"cucina": {"age": None, "last_seen": None}, "other": {"age": 9999}}}


class EchoCheckTest(unittest.TestCase):
    def dev(self, age, up=5000, **kw):
        return {"server_uptime": up, "devices": {"cucina": {"age": age, "last_seen": "t", "app_version": "1.0", **kw}}}

    def test_logic(self):
        seen = set()
        self.assertEqual(ec.check(DATA, seen, ["cucina"], 600), [])  # never seen (TECHO5 days): silent, and not remembered
        self.assertEqual(seen, set())
        self.assertEqual(ec.check(self.dev(30), seen, ["cucina"], 600), [])
        self.assertEqual(seen, {"cucina"})
        self.assertEqual(ec.check(self.dev(600), seen, ["cucina"], 600), [])  # the limit itself is fine
        p = ec.check(self.dev(900), seen, ["cucina"], 600)
        self.assertEqual(len(p), 1)
        self.assertIn("15 min", p[0])
        self.assertEqual(ec.check(self.dev(None, up=100), seen, ["cucina"], 600), [])  # server just restarted: grace
        self.assertEqual(len(ec.check(self.dev(None, up=5000), seen, ["cucina"], 600)), 1)
        self.assertEqual(ec.check({"server_uptime": 1, "devices": {}}, set(), ["cucina"], 600), [])  # device not in cucina-app at all

    def test_main(self):
        box = {"d": self.dev(30)}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                b = json.dumps(box["d"]).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/devices"
        with tempfile.TemporaryDirectory() as t:
            st = str(Path(t) / "seen")
            run = lambda: ec.main(["--url", url, "--state", st])
            self.assertEqual(run(), 0)
            self.assertEqual(Path(st).read_text().split(), ["cucina"])  # remembered across runs
            box["d"] = self.dev(1200)
            self.assertEqual(run(), 1)
            self.assertEqual(ec.main(["--url", "http://127.0.0.1:1/x", "--state", st]), 2)  # cannot tell
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
