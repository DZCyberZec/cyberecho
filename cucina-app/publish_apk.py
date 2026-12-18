#!/usr/bin/env python3
"""S6: publish a signed CyberTick APK for the OTA endpoints (apps/latest.json + the apk), stdlib only.

    python3 publish_apk.py CyberTick.apk --apps-dir apps [--version-code N --version-name X] [--pin-cert]
    python3 publish_apk.py app-armeabi-v7a-release.apk app-arm64-v8a-release.apk --apps-dir apps     # one APK per ABI (splits)

With several APKs each one's ABI and version code come from `aapt2 dump badging`; the armeabi-v7a one is required: it is the top-level
entry of latest.json, what the Echo (and any app that does not send its ABIs) downloads; the others are listed under "abis" and the
server hands a device the APK of the first of its ABIs it has. Every APK goes through the same checks; nothing is written unless all pass.

Refuses (exit 1, nothing written) unless: `apksigner verify` passes, the APK has exactly one signer and its certificate SHA-256 is the
release one (apps/release-cert.sha256, or --cert-sha256; --pin-cert writes it from this APK, once), the package is the app's, and the
version_code is higher than the published one (--force to override). Version and package come from `aapt2 dump badging` unless given.
The apk is copied before latest.json, both atomically, so the server never sees a half-published release.
Then copy apps/ to cyberhub (apk first, latest.json last): scp apps/cybertick-N.apk apps/latest.json cyberhub:/opt/cyberecho/cucina-app/apps/
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def tool(name, env):
    """$ENV, then PATH, then the newest Android SDK build-tools / cmdline-tools."""
    if os.environ.get(env):
        return os.environ[env]
    if shutil.which(name):
        return shutil.which(name)
    roots = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"), "~/Library/Android/sdk", "~/Android/Sdk"]
    found = sorted(g for r in roots if r for g in glob.glob(os.path.expanduser(f"{r}/*/*/{name}")))
    return found[-1] if found else None


def run(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode:
        sys.exit(f"{Path(cmd[0]).name} failed: {(r.stdout + r.stderr).strip()[-300:]}")
    return r.stdout


def norm(h):
    h = re.sub(r"[^0-9a-fA-F]", "", h).lower()
    if len(h) != 64:
        sys.exit("a certificate fingerprint is 64 hex digits (SHA-256)")
    return h


def publish(apk, apps, cert=None, pin=False, code=None, name=None, package="it.cyberzec.cybertick", force=False):
    """[apk]: a path, or a list of paths (one per ABI, see the module doc). Returns latest.json's content."""
    apks = [Path(a) for a in (apk if isinstance(apk, (list, tuple)) else [apk])]
    many = len(apks) > 1
    apksigner = tool("apksigner", "APKSIGNER") or sys.exit("apksigner not found (Android SDK build-tools; or set APKSIGNER)")
    got, pinfile = None, apps / "release-cert.sha256"
    for a in apks:
        certs = re.findall(r"^Signer #\d+ certificate SHA-256 digest: (\S+)", run(apksigner, "verify", "--print-certs", str(a)), re.M)
        if len(certs) != 1:
            sys.exit(f"{a.name}: expected one signer, found {len(certs)}")
        if got not in (None, norm(certs[0])):
            sys.exit(f"{a.name}: signed by another certificate than the other APKs")
        got = norm(certs[0])
    want = cert or (pinfile.read_text() if pinfile.exists() else None)
    if want is None and not pin:
        sys.exit(f"no release certificate to compare with: this APK is signed by {got}; check it is the right key, then --pin-cert")
    elif want is not None and norm(want) != got:
        sys.exit(f"WRONG SIGNER: the APK certificate is {got}, the release one is {norm(want)}")
    infos = []  # (abi, code, apk)
    for a in apks:
        if many or not (code and name):
            aapt2 = tool("aapt2", "AAPT2") or sys.exit("aapt2 not found (Android SDK build-tools): pass --version-code and --version-name")
            out = run(aapt2, "dump", "badging", str(a))
            m = re.search(r"^package: name='([^']*)' versionCode='(\d+)' versionName='([^']*)'", out, re.M)
            if not m or m[1] != package:
                sys.exit(f"{a.name}: package is {m and m[1]}, expected {package}")
            if name and name != m[3]:
                sys.exit(f"{a.name}: version name {m[3]}, the others {name}")
            c, name = (code if (code and not many) else int(m[2])), name or m[3]
            abis = re.search(r"^native-code: (.*)$", out, re.M)
            abis = re.findall(r"'([^']+)'", abis[1]) if abis else []
            if many and len(abis) != 1:
                sys.exit(f"{a.name}: expected one ABI (a split), found {abis or 'none'}")
        else:
            c, abis = code, ["armeabi-v7a"]  # one APK, versions given: the old single-APK release
        if c <= 0:
            sys.exit(f"version_code must be positive, got {c}")
        infos.append((abis[0] if many else "armeabi-v7a", c, a))  # one APK is the default entry whatever it contains
    if len({i[0] for i in infos}) != len(infos):
        sys.exit("two APKs for the same ABI")
    if many and "armeabi-v7a" not in {i[0] for i in infos}:
        sys.exit("an armeabi-v7a APK is required (the Echo's, and the one an app that sends no ABI gets)")
    latest = apps / "latest.json"
    if latest.exists() and not force:
        old = json.loads(latest.read_text())
        had = {"armeabi-v7a": old["version_code"], **{k: v["version_code"] for k, v in old.get("abis", {}).items()}}
        for abi, c, _ in infos:
            if abi in had and c <= had[abi]:
                sys.exit(f"version_code {c} ({abi}) is not higher than the published {had[abi]} (--force)")
    if want is None:  # --pin-cert, and everything else checked out
        pinfile.write_text(got + "\n")
        print("release certificate pinned:", got)
    entries = {}
    for abi, c, a in infos:  # every apk first, latest.json last
        dest = apps / f"cybertick-{c}.apk"
        shutil.copyfile(a, str(dest) + ".tmp")
        os.chmod(str(dest) + ".tmp", 0o644)
        os.replace(str(dest) + ".tmp", dest)
        entries[abi] = {"version_code": c, "file": dest.name, "sha256": hashlib.sha256(Path(a).read_bytes()).hexdigest()}
    top = entries.get("armeabi-v7a") or next(iter(entries.values()))
    meta = {"version_code": top["version_code"], "version_name": name, "file": top["file"], "sha256": top["sha256"], "cert_sha256": got}
    if many:
        meta["abis"] = entries
    Path(str(latest) + ".tmp").write_text(json.dumps(meta, indent=1) + "\n")
    os.chmod(str(latest) + ".tmp", 0o644)
    os.replace(str(latest) + ".tmp", latest)
    return meta


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("apk", nargs="+", help="one APK, or one per ABI")
    ap.add_argument("--apps-dir", default="apps")
    ap.add_argument("--cert-sha256", help="expected signer certificate (default: apps/release-cert.sha256)")
    ap.add_argument("--pin-cert", action="store_true", help="first release only: remember this APK's certificate as the release one")
    ap.add_argument("--version-code", type=int)
    ap.add_argument("--version-name")
    ap.add_argument("--package", default="it.cyberzec.cybertick")
    ap.add_argument("--force", action="store_true", help="publish even if version_code is not higher (a rollback)")
    a = ap.parse_args()
    m = publish(a.apk if len(a.apk) > 1 else a.apk[0], Path(a.apps_dir), a.cert_sha256, a.pin_cert, a.version_code, a.version_name, a.package, a.force)
    for abi, e in (m.get("abis") or {"armeabi-v7a": m}).items():
        print(f"published {e['file']} {abi} version {m['version_name']} ({e['version_code']}) sha256 {e['sha256']}")


if __name__ == "__main__":
    main()
