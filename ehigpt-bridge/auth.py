"""Sign in with ChatGPT (open-source plan-usage flow) and the local credential store.

Follows https://developers.openai.com/siwc/token-sharing-open-source/sign-in and
/profiles-and-sessions. Tokens, the authorization URL and request contents are never logged.
"""

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import secrets
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import jwt

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = ISSUER + "/api/accounts/authorize"
TOKEN_URL = ISSUER + "/api/accounts/oauth/token"
JWKS_URL = ISSUER + "/.well-known/jwks.json"
DISCOVERY_URL = ISSUER + "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
DYNAMIC_CLIENT = "dynamic_agent_client"
APP_NAME = "CyberEcho"
CALLBACK_PATH = "/auth/callback"
# Refresh this long before expiry, so a voice turn never starts with a token about to lapse.
REFRESH_MARGIN = 120
# Refresh codes that mean the token set is dead: clear it and sign in again (errors-and-recovery).
TERMINAL_REFRESH_ERRORS = {"invalid_grant", "invalid_refresh_token", "token_expired",
                           "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}


class LoginError(Exception):
    """Sign-in failed; the message is safe to show (no tokens in it)."""


class AuthError(Exception):
    """No usable access token; the message is safe to show."""


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "ehigpt-bridge"


def _ensure_dir(d):
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)


def _write_private(path, text):
    """Atomic owner-only write: a crash leaves the old file, never a half-written one."""
    _ensure_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def host_id(d):
    """This host's stable ext_agent_host_id, made once. Kept apart from credentials.json so copying
    credentials to a VM never overwrites the VM's own host ID (self-hosted-vms)."""
    p = d / "host_id"
    with locked(d):  # two first runs must not each make their own
        if not p.exists():
            _write_private(p, "urn:uuid:" + str(uuid.uuid4()))
        return p.read_text().strip()


def load(d):
    p = d / "credentials.json"
    return json.loads(p.read_text()) if p.exists() else None


def save(d, creds):
    _write_private(d / "credentials.json", json.dumps(creds, indent=2))


@contextlib.contextmanager
def locked(d):
    """Exclusive lock across processes, so two never refresh the same rotating token."""
    _ensure_dir(d)
    fd = os.open(d / "credentials.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _post_form(url, fields, timeout=30):
    """POST a form; returns (status, json object or {}). Status 0 = no answer (network)."""
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read(1 << 16)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(1 << 16)
    except (urllib.error.URLError, OSError):  # TimeoutError is an OSError
        return 0, {}
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return status, {}
    return status, body if isinstance(body, dict) else {}


def _error_code(body):
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("code") or err.get("type")
    return err if isinstance(err, str) else None


def _get_json(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            body = json.loads(r.read(1 << 16))
    except (urllib.error.URLError, OSError, ValueError):
        raise LoginError("could not reach auth.openai.com: check the network") from None
    if not isinstance(body, dict):
        raise LoginError("unexpected answer from auth.openai.com")
    return body


def fetch_jwks():
    return _get_json(JWKS_URL)


def _token_set(body, now):
    """The fields of a token response that must be right before anything is saved."""
    at, rt, exp, kind = body.get("access_token"), body.get("refresh_token"), body.get("expires_in", 3600), body.get("token_type", "Bearer")
    if not (isinstance(at, str) and at and isinstance(rt, str) and rt):
        raise ValueError("missing tokens")
    if isinstance(exp, bool) or not isinstance(exp, int) or not 0 < exp <= 86400:
        raise ValueError("bad expires_in")
    if not isinstance(kind, str) or kind.lower() != "bearer":
        raise ValueError("bad token_type")
    return {"access_token": at, "refresh_token": rt, "token_type": "Bearer", "expires_in": exp,
            "saved_at": now, "expires_at": now + exp}


def verify_id_token(id_token, client_id, nonce, jwks):
    """Signature against OpenAI's JWKS, then issuer, audience, expiry, nonce and subject."""
    try:
        kid = jwt.get_unverified_header(id_token).get("kid")
        key = next((k for k in jwt.PyJWKSet.from_dict(jwks).keys if k.key_id == kid), None)
        if key is None:
            raise LoginError("ID token signed with an unknown key")
        claims = jwt.decode(id_token, key.key, algorithms=["RS256"], audience=client_id,
                            issuer=ISSUER, leeway=5,
                            options={"require": ["exp", "iat", "sub", "iss", "aud"]})
    except jwt.PyJWTError as e:
        raise LoginError(f"ID token rejected: {type(e).__name__}") from None
    if not isinstance(claims.get("nonce"), str) or not secrets.compare_digest(claims["nonce"], nonce):
        raise LoginError("ID token nonce does not match")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise LoginError("ID token has no subject")
    return claims


def check_callback(query, pending):
    """Validate the loopback callback; returns (code, issued client_id)."""
    state = query.get("state", "")
    if not secrets.compare_digest(state, pending["state"]):
        raise LoginError("callback state does not match this sign-in")
    if "error" in query:
        raise LoginError(f"sign-in refused: {query['error']}")
    if not query.get("code"):
        raise LoginError("callback has no authorization code")
    issued = query.get("client_id")
    if pending["client_id"] == DYNAMIC_CLIENT:
        if not issued or issued == DYNAMIC_CLIENT:
            raise LoginError("registration incomplete: no issued client ID")
    elif issued and issued != pending["client_id"]:
        raise LoginError("callback returned a different client ID")
    return query["code"], issued or pending["client_id"]


def finish_login(d, tokens, client_id, nonce, jwks, now=None):
    """Validate the token response and save it. Single-account prototype."""
    claims = verify_id_token(tokens.get("id_token", ""), client_id, nonce, jwks)
    scope = tokens.get("scope", "")
    scopes = scope.split() if isinstance(scope, str) else []
    # shortcut: plan usage not granted = sign-in not saved; a multi-mode app would keep it disabled.
    if PLAN_SCOPE not in scopes:
        raise LoginError("ChatGPT plan usage was not granted")
    try:
        token_set = _token_set(tokens, time.time() if now is None else now)
    except ValueError as e:
        raise LoginError(f"token response rejected: {e}") from None
    creds = {"email": claims.get("email", ""), "issuer": ISSUER, "subject": claims["sub"],
             "client_id": client_id, "id_token": tokens["id_token"], "scopes": sorted(scopes)} | token_set
    with locked(d):
        current = load(d)  # read under the lock: another sign-in may have finished meanwhile
        # shortcut: one account only; a re-login as another person or client is refused, not added.
        if current and (current.get("subject") != claims["sub"] or current.get("client_id") != client_id):
            raise LoginError("signed in as a different account or client than the saved one")
        save(d, creds)
    return creds


def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def login(d, port=1455, open_browser=webbrowser.open, wait=300):
    """Browser sign-in with PKCE on a 127.0.0.1 loopback callback."""
    existing = load(d)
    client_id = existing["client_id"] if existing else DYNAMIC_CLIENT
    verifier = secrets.token_urlsafe(64)
    pending = {"state": secrets.token_urlsafe(32), "nonce": secrets.token_urlsafe(32), "client_id": client_id}
    redirect = f"http://127.0.0.1:{port}{CALLBACK_PATH}"
    params = {
        "client_id": client_id, "response_type": "code", "redirect_uri": redirect, "scope": SCOPES,
        "resource": RESOURCE, "state": pending["state"], "nonce": pending["nonce"],
        "code_challenge_method": "S256",
        "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
        "ext_agent_host_id": host_id(d),
    }
    if existing:
        if existing.get("id_token"):  # cleared by logout
            params["id_token_hint"] = existing["id_token"]
        if existing.get("email"):
            params["login_hint"] = existing["email"]
    else:
        params["agent_name_hint"] = APP_NAME

    got = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            if u.path != CALLBACK_PATH:
                self.send_error(404)
                return
            got.update(urllib.parse.parse_qsl(u.query))
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Accesso ricevuto: puoi chiudere questa finestra.".encode())

        def log_message(self, *args):
            pass  # the callback URL carries the code: never log it

    with HTTPServer(("127.0.0.1", port), Callback) as srv:  # listener up before the browser opens
        srv.timeout = 1
        if not open_browser(AUTHORIZE_URL + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)):
            raise LoginError("could not open a browser on this machine")
        deadline = time.time() + wait
        while not got and time.time() < deadline:
            srv.handle_request()
    if not got:
        raise LoginError("no callback from the browser in time")
    code, client_id = check_callback(got, pending)
    status, tokens = _post_form(TOKEN_URL, {
        "grant_type": "authorization_code", "client_id": client_id, "code": code,
        "code_verifier": verifier, "redirect_uri": redirect, "resource": RESOURCE})
    if status == 0:
        raise LoginError("could not reach auth.openai.com: check the network")
    if status != 200:
        raise LoginError(f"code exchange failed (HTTP {status}, {_error_code(tokens) or 'no code'})")
    return finish_login(d, tokens, client_id, pending["nonce"], fetch_jwks())


def _plan_on(creds):
    return PLAN_SCOPE in (creds.get("scopes") or [])


def access_token(d, now=time.time, timeout=30):
    """A valid access token with ChatGPT plan permission, refreshed under the lock near expiry."""
    creds = load(d)
    if not creds or not (creds.get("access_token") or creds.get("refresh_token")):
        raise AuthError("not signed in: run `python ehigpt.py login`")
    if not _plan_on(creds):
        raise AuthError("ChatGPT plan usage is not allowed for this sign-in: run `python ehigpt.py login` again")
    if creds.get("access_token") and creds.get("expires_at", 0) - now() > REFRESH_MARGIN:
        return creds["access_token"]
    with locked(d):
        creds = load(d)  # another process may have refreshed while we waited
        if not creds or not creds.get("refresh_token"):
            raise AuthError("not signed in: run `python ehigpt.py login`")
        if not _plan_on(creds):
            raise AuthError("ChatGPT plan usage is not allowed for this sign-in: run `python ehigpt.py login` again")
        if creds.get("access_token") and creds.get("expires_at", 0) - now() > REFRESH_MARGIN:
            return creds["access_token"]
        status, body = _post_form(TOKEN_URL, {
            "grant_type": "refresh_token", "client_id": creds["client_id"],
            "refresh_token": creds["refresh_token"], "resource": RESOURCE}, timeout)
        if status == 0:
            raise AuthError("could not reach auth.openai.com to renew the token; credentials kept")
        if status != 200:
            if _error_code(body) in TERMINAL_REFRESH_ERRORS:
                creds["access_token"] = creds["refresh_token"] = ""
                save(d, creds)
                raise AuthError("ChatGPT session ended: run `python ehigpt.py login` again")
            raise AuthError(f"token refresh failed (HTTP {status}); credentials kept")
        # A 200 has consumed the old refresh token: whatever comes back is saved before any check fails.
        rt = body.get("refresh_token")
        try:
            token_set = _token_set(body, now())
        except ValueError:
            if isinstance(rt, str) and rt:
                creds.update(refresh_token=rt, access_token="", expires_at=0)
                save(d, creds)
            raise AuthError("token refresh answer was malformed: try again, or log in again") from None
        scope = body.get("scope")
        if scope is None:
            scopes = creds["scopes"]  # absent: the grant is unchanged
        elif isinstance(scope, str):
            scopes = sorted(scope.split())  # present, even empty: this is the grant now
        else:
            scopes = []
        creds.update(token_set, scopes=scopes)
        save(d, creds)
        if not _plan_on(creds):
            raise AuthError("ChatGPT plan usage is no longer allowed for this sign-in: run `python ehigpt.py login` again")
        return creds["access_token"]


def logout(d, sleep=time.sleep):
    """Clear local tokens (keeping account, client and host ID) and revoke the refresh token.
    Returns whether OpenAI confirmed the revocation."""
    with locked(d):
        creds = load(d)
        if not creds:
            return True
        rt, client_id = creds.get("refresh_token"), creds.get("client_id")
        creds.update(access_token="", refresh_token="", id_token="", expires_at=0)
        save(d, creds)  # cleared first: a failed revocation never leaves usable tokens here
    if not rt:
        return True
    try:
        endpoint = _get_json(DISCOVERY_URL).get("revocation_endpoint")
    except LoginError:
        return False
    if not isinstance(endpoint, str) or urllib.parse.urlsplit(endpoint).netloc != urllib.parse.urlsplit(DISCOVERY_URL).netloc:
        return False  # never send the token anywhere but the issuer's own host
    for wait in (1, 2, 4):
        status, _ = _post_form(endpoint, {"token": rt, "token_type_hint": "refresh_token", "client_id": client_id})
        if status == 200:
            return True
        if 0 < status < 500:
            return False
        sleep(wait)
    return False
