import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cameras  # noqa: E402
from tests.test_shopping import FakeHandler  # noqa: E402

PROFILE = {"id": "cucina", "screens": ["home", "telecamere"],
           "cameras": [{"id": "ingresso", "name": "Ingresso", "stream": "ingresso"}, {"id": "retro", "name": "Retro"}, {"name": "no id"}]}
JPEG = b"\xff\xd8" + b"x" * 200


class JpegHandler(FakeHandler):
    def __init__(self):
        super().__init__()
        self.wfile, self.headers_out = io.BytesIO(), []

    def send_response(self, code):
        self.sent.append((code, "jpeg"))

    def send_header(self, k, v):
        self.headers_out.append((k, v))

    def end_headers(self):
        pass


class CamerasTest(unittest.TestCase):
    def setUp(self):
        self.pw = tempfile.NamedTemporaryFile("w", delete=False)
        self.pw.write("p@ss/w0rd\n")
        self.pw.close()
        self.keep = cameras.PASSWORD_FILE, cameras._status, cameras._fetch
        cameras.PASSWORD_FILE = self.pw.name
        cameras._status = lambda: {"ingresso": True}
        cameras._cache.clear()

    def tearDown(self):
        cameras.PASSWORD_FILE, cameras._status, cameras._fetch = self.keep
        Path(self.pw.name).unlink()

    def get(self, path, profile=PROFILE):
        h = JpegHandler()
        self.assertTrue(cameras.get(h, path, profile, profile))
        return h

    def test_list_urls_carry_the_quoted_password_and_online(self):
        cams = self.get("/api/v1/cameras").sent[-1][1]["cameras"]
        self.assertEqual([c["id"] for c in cams], ["ingresso", "retro"])  # the one without id is dropped
        self.assertEqual(cams[0]["rtsp"], "rtsp://bombecam:p%40ss%2Fw0rd@192.168.1.70:8554/ingresso")
        self.assertEqual(cams[1]["hls"], "http://bombecam:p%40ss%2Fw0rd@192.168.1.70:8890/retro/index.m3u8")
        self.assertEqual([c["online"] for c in cams], [True, False])
        self.assertEqual(cams[0]["snapshot"], "api/v1/cameras/ingresso/snapshot.jpg")
        self.assertFalse(cams[0]["ptz"])

    def test_gated_and_unknown(self):
        self.assertEqual(self.get("/api/v1/cameras", {"screens": ["home"], "cameras": PROFILE["cameras"]}).sent[-1][0], 404)
        self.assertEqual(self.get("/api/v1/cameras/garage/snapshot.jpg").sent[-1][0], 404)
        self.assertEqual(self.get("/api/v1/cameras/ingresso/live").sent[-1][0], 404)
        self.assertIsNone(cameras.get(JpegHandler(), "/api/v1/camerasx", PROFILE, PROFILE))
        self.assertIsNone(cameras.get(JpegHandler(), "/api/v1/shopping", PROFILE, PROFILE))

    def test_snapshot_is_cached_two_seconds(self):
        calls = []
        cameras._fetch = lambda s: calls.append(s) or JPEG
        self.assertEqual(cameras.snapshot("ingresso", now=100.0), (200, JPEG))
        self.assertEqual(cameras.snapshot("ingresso", now=101.5), (200, JPEG))
        self.assertEqual(cameras.snapshot("ingresso", now=102.5), (200, JPEG))
        self.assertEqual(calls, ["ingresso", "ingresso"])
        h = self.get("/api/v1/cameras/ingresso/snapshot.jpg")
        self.assertEqual(h.sent[-1], (200, "jpeg"))
        self.assertEqual(h.wfile.getvalue(), JPEG)

    def test_snapshot_errors(self):
        def starting(s):
            raise urllib.error.HTTPError("u", 503, "starting", {}, None)

        def down(s):
            raise urllib.error.URLError("refused")

        def slow(s):
            raise TimeoutError()
        for f, code in ((starting, 503), (down, 504), (slow, 504)):
            cameras._fetch = f
            cameras._cache.clear()
            self.assertEqual(cameras.snapshot("retro"), (code, None))
            self.assertEqual(self.get("/api/v1/cameras/retro/snapshot.jpg").sent[-1][0], code)

    def test_no_password_file_no_credentials(self):
        cameras.PASSWORD_FILE = "/nonexistent/pw"
        self.assertEqual(cameras.camera_list(PROFILE, {})[0]["rtsp"], "rtsp://192.168.1.70:8554/ingresso")


if __name__ == "__main__":
    unittest.main()
