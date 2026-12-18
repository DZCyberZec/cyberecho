import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish_apk  # noqa: E402

REL = "AA:BB:" + "cc" * 30  # 32 bytes, as apksigner prints it without colons
REL_HEX = ("aabb" + "cc" * 30)


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.apps, self.apk = t / "apps", t / "x.apk"
        self.apps.mkdir()
        self.apk.write_bytes(b"APK")
        self.signer = t / "apksigner"  # stub: prints what the test puts in $FAKE_CERTS, fails if FAKE_FAIL is set
        self.signer.write_text('#!/bin/sh\n[ -n "$FAKE_FAIL" ] && { echo "DOES NOT VERIFY" >&2; exit 1; }\nprintf "%s" "$FAKE_CERTS"\n')
        self.signer.chmod(self.signer.stat().st_mode | stat.S_IXUSR)
        os.environ.update(APKSIGNER=str(self.signer), FAKE_CERTS=f"Signer #1 certificate DN: CN=x\nSigner #1 certificate SHA-256 digest: {REL_HEX}\n")
        os.environ.pop("FAKE_FAIL", None)

    def tearDown(self):
        self.tmp.cleanup()

    def pub(self, **kw):
        return publish_apk.publish(self.apk, self.apps, code=kw.pop("code", 7), name=kw.pop("name", "1.2"), **kw)

    def test_publish_pin_and_checks(self):
        with self.assertRaises(SystemExit) as e:
            self.pub()  # nothing to compare with: needs an explicit --pin-cert
        self.assertIn("pin-cert", str(e.exception))
        self.assertFalse((self.apps / "latest.json").exists())
        m = self.pub(pin=True)
        self.assertEqual((m["version_code"], m["file"], m["sha256"]), (7, "cybertick-7.apk", hashlib.sha256(b"APK").hexdigest()))
        self.assertEqual(json.loads((self.apps / "latest.json").read_text())["file"], "cybertick-7.apk")
        self.assertEqual((self.apps / "cybertick-7.apk").read_bytes(), b"APK")
        self.assertEqual(stat.S_IMODE((self.apps / "latest.json").stat().st_mode), 0o644)
        self.assertEqual((self.apps / "release-cert.sha256").read_text().strip(), REL_HEX)
        self.assertFalse(list(self.apps.glob("*.tmp")))
        with self.assertRaises(SystemExit) as e:
            self.pub()  # same version_code: no silent downgrade or re-publish
        self.assertIn("not higher", str(e.exception))
        self.assertEqual(self.pub(code=8, name="1.3")["version_code"], 8)
        self.assertEqual(self.pub(code=8, force=True)["version_code"], 8)

    def test_wrong_signer_changes_nothing(self):
        self.pub(pin=True)
        before = (self.apps / "latest.json").read_text()
        os.environ["FAKE_CERTS"] = "Signer #1 certificate SHA-256 digest: " + "00" * 32 + "\n"
        with self.assertRaises(SystemExit) as e:
            self.pub(code=9)
        self.assertIn("WRONG SIGNER", str(e.exception))
        self.assertEqual((self.apps / "latest.json").read_text(), before)
        self.assertFalse((self.apps / "cybertick-9.apk").exists())
        os.environ["FAKE_CERTS"] = f"Signer #1 certificate SHA-256 digest: {REL_HEX}\nSigner #2 certificate SHA-256 digest: {REL_HEX}\n"
        with self.assertRaises(SystemExit):
            self.pub(code=9)  # two signers
        os.environ["FAKE_FAIL"] = "1"
        with self.assertRaises(SystemExit) as e:
            self.pub(code=9)
        self.assertIn("DOES NOT VERIFY", str(e.exception))

    def test_one_apk_per_abi(self):
        t = Path(self.tmp.name)
        aapt = t / "aapt2"  # stub: the badging of the file it is given (its name says ABI and version code)
        aapt.write_text('#!/bin/sh\ncase "$3" in *arm64*) echo "package: name=\'it.cyberzec.cybertick\' versionCode=\'4030\' versionName=\'0.2.0\'"; echo "native-code: \'arm64-v8a\'";;\n'
                        '*v7a*) echo "package: name=\'it.cyberzec.cybertick\' versionCode=\'3030\' versionName=\'0.2.0\'"; echo "native-code: \'armeabi-v7a\'";;\n'
                        '*) echo "package: name=\'x.y\' versionCode=\'1\' versionName=\'1\'";; esac\n')
        aapt.chmod(aapt.stat().st_mode | stat.S_IXUSR)
        os.environ["AAPT2"] = str(aapt)
        v7a, a64 = t / "app-armeabi-v7a.apk", t / "app-arm64-v8a.apk"
        v7a.write_bytes(b"V7A")
        a64.write_bytes(b"A64")
        with self.assertRaises(SystemExit) as e:
            publish_apk.publish([a64, a64], self.apps, pin=True)
        self.assertIn("same ABI", str(e.exception))
        with self.assertRaises(SystemExit) as e:
            publish_apk.publish([a64, t / "x.apk"], self.apps, pin=True)  # x.apk does not exist: aapt2 says another package
        self.assertFalse(list(self.apps.glob("*.apk")))
        m = publish_apk.publish([a64, v7a], self.apps, pin=True)
        self.assertEqual((m["version_code"], m["file"]), (3030, "cybertick-3030.apk"))  # the top level is the v7a one: the Echo keeps its small APK
        self.assertEqual(m["abis"]["arm64-v8a"]["file"], "cybertick-4030.apk")
        self.assertEqual((self.apps / "cybertick-4030.apk").read_bytes(), b"A64")
        self.assertEqual(json.loads((self.apps / "latest.json").read_text())["abis"]["armeabi-v7a"]["sha256"], hashlib.sha256(b"V7A").hexdigest())
        with self.assertRaises(SystemExit) as e:
            publish_apk.publish([a64, v7a], self.apps)  # same codes again
        self.assertIn("not higher", str(e.exception))
        os.environ.pop("AAPT2")

    def test_explicit_cert_and_format(self):
        self.assertEqual(self.pub(cert=REL)["cert_sha256"], REL_HEX)  # colons and case do not matter
        with self.assertRaises(SystemExit):
            publish_apk.norm("abc")


if __name__ == "__main__":
    unittest.main()
