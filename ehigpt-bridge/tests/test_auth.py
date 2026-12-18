"""OAuth callback and ID-token checks, the credential store and refresh, with a mocked auth server."""

import base64
import hashlib
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True) | {"kid": "k1", "alg": "RS256", "use": "sig"}
JWKS = {"keys": [JWK]}
CLIENT = "oaiapp_test"


def id_token(key=KEY, kid="k1", **over):
    now = int(time.time())
    claims = {"iss": auth.ISSUER, "aud": CLIENT, "sub": "user-1", "email": "a@b.c",
              "iat": now, "exp": now + 600, "nonce": "N"} | over
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def tokens(**over):
    return {"id_token": id_token(), "access_token": "AT", "refresh_token": "RT", "expires_in": 3600,
            "token_type": "Bearer", "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"} | over


class AuthServer:
    """Fake auth.openai.com: /token (code and refresh grants), /jwks, /discovery and /revoke."""

    def __init__(self):
        self.calls, self.refresh_reply, self.code_challenge, self.nonce = [], None, None, None
        self.revocations, self.revoke_status, self.revocation_endpoint = [], 200, None
        a = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/discovery":
                    return self._json(200, {"revocation_endpoint": a.revocation_endpoint or a.base + "/revoke"})
                self._json(200, JWKS)

            def do_POST(self):
                form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                if self.path == "/revoke":
                    a.revocations.append(form)
                    return self._json(a.revoke_status, {})
                a.calls.append(form)
                if form["grant_type"] == "authorization_code":
                    digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=")
                    if digest.decode() != a.code_challenge or form["code"] != "CODE":
                        return self._json(400, {"error": "invalid_grant"})
                    return self._json(200, tokens(id_token=id_token(nonce=a.nonce)))
                time.sleep(0.2)  # a slow refresh widens the race window
                self._json(*a.refresh_reply)

            def _json(self, status, obj):
                data = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = base = f"http://127.0.0.1:{self.srv.server_port}"
        self.patches = [mock.patch.object(auth, "TOKEN_URL", base + "/token"),
                        mock.patch.object(auth, "JWKS_URL", base + "/jwks"),
                        mock.patch.object(auth, "DISCOVERY_URL", base + "/discovery")]
        for p in self.patches:
            p.start()

    def close(self):
        for p in self.patches:
            p.stop()
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "ehigpt-bridge"
        self.addCleanup(self.tmp.cleanup)


class IDTokenTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(auth.verify_id_token(id_token(), CLIENT, "N", JWKS)["sub"], "user-1")

    def test_rejections(self):
        bad = {
            "nonce": id_token(nonce="other"), "no nonce": id_token(nonce=None),
            "audience": id_token(aud="oaiapp_other"), "issuer": id_token(iss="https://evil.example"),
            "expired": id_token(exp=int(time.time()) - 60), "no sub": id_token(sub=None),
            "empty sub": id_token(sub=""), "signature": id_token(key=OTHER), "unknown kid": id_token(kid="k9"),
            "garbage": "not.a.jwt",
        }
        for why, tok in bad.items():
            with self.subTest(why), self.assertRaises(auth.LoginError):
                auth.verify_id_token(tok, CLIENT, "N", JWKS)

    def test_hs256_with_public_key_is_rejected(self):
        tok = jwt.encode({"iss": auth.ISSUER, "aud": CLIENT, "sub": "x", "iat": 1, "exp": 2**31, "nonce": "N"},
                         "x" * 40, algorithm="HS256", headers={"kid": "k1"})
        with self.assertRaises(auth.LoginError):
            auth.verify_id_token(tok, CLIENT, "N", JWKS)


class CallbackTest(unittest.TestCase):
    new = {"state": "S", "nonce": "N", "client_id": auth.DYNAMIC_CLIENT}

    def test_new_registration(self):
        self.assertEqual(auth.check_callback({"state": "S", "code": "C", "client_id": CLIENT}, self.new), ("C", CLIENT))

    def test_rejections(self):
        reauth = {"state": "S", "nonce": "N", "client_id": CLIENT}
        cases = [({"state": "X", "code": "C", "client_id": CLIENT}, self.new),
                 ({"code": "C", "client_id": CLIENT}, self.new),
                 ({"state": "S", "error": "access_denied"}, self.new),
                 ({"state": "S", "client_id": CLIENT}, self.new),
                 ({"state": "S", "code": "C"}, self.new),
                 ({"state": "S", "code": "C", "client_id": auth.DYNAMIC_CLIENT}, self.new),
                 ({"state": "S", "code": "C", "client_id": "oaiapp_other"}, reauth)]
        for q, pending in cases:
            with self.subTest(q), self.assertRaises(auth.LoginError):
                auth.check_callback(q, pending)

    def test_reauth_may_omit_client_id(self):
        self.assertEqual(auth.check_callback({"state": "S", "code": "C"}, {"state": "S", "client_id": CLIENT}), ("C", CLIENT))


class FinishLoginTest(Base):
    def test_saves_private(self):
        auth.finish_login(self.cfg, tokens(), CLIENT, "N", JWKS)
        f = self.cfg / "credentials.json"
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg).st_mode), 0o700)
        c = auth.load(self.cfg)
        self.assertEqual((c["subject"], c["client_id"], c["refresh_token"]), ("user-1", CLIENT, "RT"))

    def test_plan_scope_required(self):
        with self.assertRaises(auth.LoginError):
            auth.finish_login(self.cfg, tokens(scope="openid profile email offline_access"), CLIENT, "N", JWKS)
        self.assertIsNone(auth.load(self.cfg))

    def test_other_account_on_reauth_rejected(self):
        auth.finish_login(self.cfg, tokens(id_token=id_token(sub="user-2")), CLIENT, "N", JWKS)
        with self.assertRaises(auth.LoginError):
            auth.finish_login(self.cfg, tokens(), CLIENT, "N", JWKS)
        self.assertEqual(auth.load(self.cfg)["subject"], "user-2")

    def test_parallel_sign_ins_from_empty_keep_the_first(self):
        # Both browser attempts began with no saved account; the second to finish must not overwrite.
        auth.finish_login(self.cfg, tokens(refresh_token="RT-A"), CLIENT, "N", JWKS)
        other = tokens(id_token=id_token(sub="user-9", aud="oaiapp_other"), refresh_token="RT-B")
        with self.assertRaises(auth.LoginError):
            auth.finish_login(self.cfg, other, "oaiapp_other", "N", JWKS)
        c = auth.load(self.cfg)
        self.assertEqual((c["subject"], c["client_id"], c["refresh_token"]), ("user-1", CLIENT, "RT-A"))

    def test_malformed_token_response_rejected(self):
        for bad in (tokens(expires_in="3600"), tokens(expires_in=True), tokens(token_type="mac"), tokens(access_token=5)):
            with self.subTest(bad), self.assertRaises(auth.LoginError):
                auth.finish_login(self.cfg, bad, CLIENT, "N", JWKS)
        self.assertIsNone(auth.load(self.cfg))


class StoreTest(Base):
    def test_failed_write_keeps_old_file(self):
        auth.save(self.cfg, {"v": 1})
        with mock.patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            auth.save(self.cfg, {"v": 2})
        self.assertEqual(auth.load(self.cfg), {"v": 1})
        self.assertEqual(sorted(p.name for p in self.cfg.iterdir()), ["credentials.json"])

    def test_host_id_stable_and_private(self):
        h = auth.host_id(self.cfg)
        self.assertTrue(h.startswith("urn:uuid:"))
        self.assertEqual(auth.host_id(self.cfg), h)
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg / "host_id").st_mode), 0o600)

    def test_host_id_first_creation_is_serialized(self):
        got = []
        with mock.patch.object(auth.uuid, "uuid4", side_effect=lambda: (time.sleep(0.05), auth.uuid.UUID(int=len(got) + 1))[1]):
            threads = [threading.Thread(target=lambda: got.append(auth.host_id(self.cfg))) for _ in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(set(got)), 1)


class RefreshTest(Base):
    def setUp(self):
        super().setUp()
        self.srv = AuthServer()
        self.addCleanup(self.srv.close)
        auth.save(self.cfg, {"client_id": CLIENT, "subject": "user-1", "access_token": "OLD", "refresh_token": "RT1",
                             "expires_at": time.time() + 30, "scopes": [auth.PLAN_SCOPE]})

    def test_fresh_token_not_refreshed(self):
        c = auth.load(self.cfg) | {"expires_at": time.time() + 3600}
        auth.save(self.cfg, c)
        self.assertEqual(auth.access_token(self.cfg), "OLD")
        self.assertEqual(self.srv.calls, [])

    def test_concurrent_refresh_happens_once(self):
        self.srv.refresh_reply = (200, {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 3600,
                                        "scope": "chatgpt.tokens.use.direct offline_access"})
        got = []
        threads = [threading.Thread(target=lambda: got.append(auth.access_token(self.cfg))) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(got, ["NEW"] * 5)
        self.assertEqual(len(self.srv.calls), 1)
        call = self.srv.calls[0]
        self.assertEqual((call["grant_type"], call["client_id"], call["refresh_token"], call["resource"]),
                         ("refresh_token", CLIENT, "RT1", auth.RESOURCE))
        self.assertNotIn("scope", call)
        c = auth.load(self.cfg)
        self.assertEqual((c["refresh_token"], c["client_id"]), ("RT2", CLIENT))
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg / "credentials.json").st_mode), 0o600)

    def test_terminal_refresh_error_clears_tokens(self):
        self.srv.refresh_reply = (400, {"error": "refresh_token_reused"})
        with self.assertRaises(auth.AuthError):
            auth.access_token(self.cfg)
        c = auth.load(self.cfg)
        self.assertEqual((c["access_token"], c["refresh_token"], c["client_id"]), ("", "", CLIENT))

    def test_transient_refresh_error_keeps_tokens(self):
        self.srv.refresh_reply = (503, {"detail": "busy"})
        with self.assertRaises(auth.AuthError):
            auth.access_token(self.cfg)
        self.assertEqual(auth.load(self.cfg)["refresh_token"], "RT1")

    def test_refresh_without_plan_scope_saves_new_tokens_and_disables(self):
        for scope in ("openid", ""):  # a narrower grant, and an explicitly empty one
            with self.subTest(scope=scope):
                self.setUp()
                self.srv.refresh_reply = (200, {"access_token": "NEW", "refresh_token": "RT2", "scope": scope})
                with self.assertRaises(auth.AuthError):
                    auth.access_token(self.cfg)
                c = auth.load(self.cfg)
                self.assertEqual((c["refresh_token"], c["access_token"]), ("RT2", "NEW"))  # consumed RT1 not kept
                self.assertNotIn(auth.PLAN_SCOPE, c["scopes"])
                with self.assertRaises(auth.AuthError):  # next call: no token returned, no refresh
                    auth.access_token(self.cfg)
                self.assertEqual(len(self.srv.calls), 1)

    def test_refresh_without_scope_field_keeps_grant(self):
        self.srv.refresh_reply = (200, {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 3600})
        self.assertEqual(auth.access_token(self.cfg), "NEW")
        self.assertEqual(auth.load(self.cfg)["scopes"], [auth.PLAN_SCOPE])

    def test_disabled_plan_blocks_fresh_token(self):
        auth.save(self.cfg, auth.load(self.cfg) | {"expires_at": time.time() + 3600, "scopes": ["openid"]})
        with self.assertRaises(auth.AuthError):
            auth.access_token(self.cfg)
        self.assertEqual(self.srv.calls, [])

    def test_malformed_refresh_keeps_new_refresh_token_only(self):
        self.srv.refresh_reply = (200, {"access_token": 5, "refresh_token": "RT2"})
        with self.assertRaises(auth.AuthError):
            auth.access_token(self.cfg)
        c = auth.load(self.cfg)
        self.assertEqual((c["refresh_token"], c["access_token"]), ("RT2", ""))
        self.srv.refresh_reply = (200, {"access_token": "NEW", "refresh_token": "RT3", "expires_in": 3600})
        self.assertEqual(auth.access_token(self.cfg), "NEW")  # recovers with RT2, never RT1
        self.assertEqual([c["refresh_token"] for c in self.srv.calls], ["RT1", "RT2"])
        for bad in ({"access_token": "A", "refresh_token": "R", "expires_in": "3600"},
                    {"access_token": "A", "refresh_token": "R", "token_type": "mac"}, {"nothing": 1}):
            self.srv.refresh_reply = (200, bad)
            auth.save(self.cfg, auth.load(self.cfg) | {"expires_at": 0})
            with self.assertRaises(auth.AuthError):
                auth.access_token(self.cfg)

    def test_network_failure_is_a_clean_error(self):
        with mock.patch.object(auth, "TOKEN_URL", "http://127.0.0.1:9/token"):
            with self.assertRaises(auth.AuthError) as e:
                auth.access_token(self.cfg)
        self.assertIn("could not reach", str(e.exception))
        self.assertEqual(auth.load(self.cfg)["refresh_token"], "RT1")


class LogoutTest(Base):
    def setUp(self):
        super().setUp()
        self.srv = AuthServer()
        self.addCleanup(self.srv.close)
        auth.host_id(self.cfg)
        auth.save(self.cfg, {"client_id": CLIENT, "subject": "user-1", "email": "a@b.c", "id_token": "ID",
                             "access_token": "AT", "refresh_token": "RT1", "expires_at": time.time() + 3600,
                             "scopes": [auth.PLAN_SCOPE]})
        self.host = auth.host_id(self.cfg)

    def check_cleared(self):
        c = auth.load(self.cfg)
        self.assertEqual((c["access_token"], c["refresh_token"], c["id_token"]), ("", "", ""))
        self.assertEqual((c["client_id"], c["subject"]), (CLIENT, "user-1"))
        self.assertEqual(auth.host_id(self.cfg), self.host)
        with self.assertRaises(auth.AuthError):
            auth.access_token(self.cfg)

    def test_success(self):
        self.assertTrue(auth.logout(self.cfg))
        self.assertEqual(self.srv.revocations, [{"token": "RT1", "token_type_hint": "refresh_token", "client_id": CLIENT}])
        self.check_cleared()

    def test_transient_failure_still_clears(self):
        self.srv.revoke_status = 503
        self.assertFalse(auth.logout(self.cfg, sleep=lambda s: None))
        self.assertEqual(len(self.srv.revocations), 3)
        self.check_cleared()

    def test_foreign_revocation_endpoint_never_gets_the_token(self):
        self.srv.revocation_endpoint = "https://evil.example/revoke"
        self.assertFalse(auth.logout(self.cfg))
        self.assertEqual(self.srv.revocations, [])
        self.check_cleared()


class LoginFlowTest(Base):
    """login() end to end: loopback listener, PKCE, code exchange and ID-token check, all local."""

    def test_new_registration(self):
        srv = AuthServer()
        self.addCleanup(srv.close)
        seen = {}

        def browser(url):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            seen.update(q)
            srv.code_challenge, srv.nonce = q["code_challenge"], q["nonce"]
            cb = q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "CODE", "state": q["state"], "client_id": CLIENT})
            threading.Thread(target=lambda: urllib.request.urlopen(cb, timeout=5).read()).start()
            return True

        creds = auth.login(self.cfg, port=_free_port(), open_browser=browser, wait=10)
        self.assertEqual((creds["client_id"], creds["subject"]), (CLIENT, "user-1"))
        self.assertEqual(seen["client_id"], auth.DYNAMIC_CLIENT)
        self.assertEqual(seen["agent_name_hint"], "CyberEcho")
        self.assertEqual(seen["resource"], auth.RESOURCE)
        self.assertEqual(seen["code_challenge_method"], "S256")
        self.assertIn("chatgpt.tokens.use.direct", seen["scope"].split())
        self.assertTrue(seen["redirect_uri"].startswith("http://127.0.0.1:"))
        self.assertTrue(seen["redirect_uri"].endswith("/auth/callback"))
        self.assertEqual(seen["ext_agent_host_id"], auth.host_id(self.cfg))
        exchange = srv.calls[0]
        self.assertEqual((exchange["client_id"], exchange["redirect_uri"]), (CLIENT, seen["redirect_uri"]))

    def test_forged_state_is_rejected_and_nothing_saved(self):
        def browser(url):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            cb = q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "CODE", "state": "forged", "client_id": CLIENT})
            threading.Thread(target=lambda: urllib.request.urlopen(cb, timeout=5).read()).start()
            return True

        with self.assertRaises(auth.LoginError):
            auth.login(self.cfg, port=_free_port(), open_browser=browser, wait=10)
        self.assertIsNone(auth.load(self.cfg))


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


if __name__ == "__main__":
    unittest.main()
