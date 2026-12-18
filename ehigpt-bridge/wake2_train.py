"""Trains the personal wake verifier (HANDOFF §12bc) on the second-stage clips in voice-capture/wake/, on cyberhub only:

  docker run --rm --network none -u 0 -v /opt/cyberecho/voice-capture/wake:/capture/wake:ro \
    -v /opt/cyberecho/ehigpt-bridge:/w --entrypoint python cyberecho-server:1 /w/wake2_train.py /w/wake2/verifier.npz.new \
    --labels labels.json
  or with Parakeet labelling each clip (only the bridge container reaches it), then docker cp /tmp/v.npz out:
  docker cp wake2_train.py cyberecho-server-bridge-1:/tmp/ && docker exec -e PYTHONPATH=/app/bridge \
    cyberecho-server-bridge-1 python /tmp/wake2_train.py /tmp/v.npz --split <a day>

A clip is the user's «Alexa» when Parakeet (the voice container, WAKE2_STT) hears "alexa" in it, as the live check does;
--labels FILE ({"<t>": 1 | 0 | -1 to leave out}) skips Parakeet. Prints a held-out check before writing: every positive
left out once, negatives in 5 folds, and a split by day (train before --split, test from it). Numbers only, no audio out.
§12be: the file is "anchored": it scores the best of the clip's last wake2.ANCHOR windows (where the word is), each
positive trained on its own best one (two rounds, starting from oWW's), each negative on every third one.
"""

import argparse
import glob
import json
import os
import sys
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wake2  # noqa: E402

LAM = 100.0  # L2: 9 positives against 1536 inputs; 10 and 1000 were worse held out (§12bc)


def fit(X, y, lam=LAM, steps=3000, lr=0.1):
    mu, sd = X.mean(0), X.std(0) + 1e-6
    Z = (X - mu) / sd
    w, b = np.zeros(Z.shape[1]), 0.0
    sw = np.where(y == 1, (y == 0).sum() / max(1, (y == 1).sum()), 1.0)  # the few positives weigh as much as all negatives
    for _ in range(steps):
        g = (1 / (1 + np.exp(-(Z @ w + b))) - y) * sw
        w -= lr * (Z.T @ g / len(y) + lam * w / len(y))
        b -= lr * g.mean()
    return {"mu": mu, "sd": sd, "w": w, "b": np.float64(b)}


def train(F, y, rounds=2):
    """F: per clip, its anchored windows (k x 1536). The anchored verifier, with the flag wake2.scores looks for."""
    pick = [0] * len(y)  # each clip's windows come with oWW's best first
    v = None
    for _ in range(rounds + 1):
        X, t = [], []
        for f, lab, j in zip(F, y, pick):
            if lab == 1:
                X.append(f[j]); t.append(1)
            else:
                X.extend(f[::3]); t.extend([0] * len(f[::3]))
        v = fit(np.array(X), np.array(t))
        pick = [int(np.argmax([wake2.verify(x, v) for x in f])) if lab == 1 else 0 for f, lab in zip(F, y)]
    v["anchored"] = np.array(1)
    return v


def best_of(f, v):
    return max(wake2.verify(x, v) for x in f)


def clips(directory):
    for f in sorted(glob.glob(os.path.join(directory, "wake-*.jsonl"))):
        for line in open(f):
            if not line.strip():
                continue
            r = json.loads(line)
            try:
                with wave.open(os.path.join(directory, r["wav"])) as w:
                    yield r, w.readframes(w.getnframes())
            except (OSError, EOFError, wave.Error):
                continue  # swept after 7 days


def main():
    a = argparse.ArgumentParser()
    a.add_argument("out")
    a.add_argument("--dir", default="/capture/wake")
    a.add_argument("--labels")
    a.add_argument("--split", default="")
    a.add_argument("--threshold", type=float, default=wake2.VERIFIER_T)
    o = a.parse_args()
    given = json.load(open(o.labels)) if o.labels else None
    T, F, y, p2 = [], [], [], []
    for r, pcm in clips(o.dir):
        e, s = wake2._embed(pcm)
        if not s:
            continue
        lab = given.get(r["t"], given.get(r["id"], -1)) if given is not None else (lambda v: -1 if v is None else int(v))(wake2.said_alexa(pcm, timeout=5))
        if lab < 0:
            continue
        a = wake2.anchored(e, s)
        a = a[int(np.argmax(s[-len(a):])):] + a[:int(np.argmax(s[-len(a):]))]  # oWW's best first: the first round's pick
        T.append(r["t"]); F.append(np.array(a)); y.append(lab); p2.append(max(s))
    y, p2 = np.array(y), np.array(p2)
    pos, neg = np.where(y == 1)[0], np.where(y == 0)[0]
    print(f"{len(pos)} positives, {len(neg)} negatives")
    held = np.zeros(len(y))
    for i in pos:
        m = np.arange(len(y)) != i
        held[i] = best_of(F[i], train([F[k] for k in np.where(m)[0]], y[m]))
    for f in np.array_split(np.random.RandomState(0).permutation(neg), 5):
        m = ~np.isin(np.arange(len(y)), f)
        v = train([F[k] for k in np.where(m)[0]], y[m])
        held[f] = [best_of(F[k], v) for k in f]
    t = o.threshold
    print("held out, positives:", " ".join(f"{h:.2f}" for h in sorted(held[pos])))
    print("held out, highest negatives:", " ".join(f"{h:.2f}" for h in sorted(held[neg])[-5:]))
    for name, ok in (("oWW >= %.2f" % wake2.THRESHOLD, p2 >= wake2.THRESHOLD), ("verifier >= %.2f" % t, held >= t),
                     ("either", (p2 >= wake2.THRESHOLD) | (held >= t))):
        print(f"{name:>18}: {int(ok[pos].sum())}/{len(pos)} real, {int(ok[neg].sum())}/{len(neg)} false")
    if o.split:
        tr = np.array([x < o.split for x in T])
        v = train([F[k] for k in np.where(tr)[0]], y[tr])
        h = np.array([best_of(F[k], v) for k in np.where(~tr)[0]])
        yt = y[~tr]
        print(f"split at {o.split}: train {int(y[tr].sum())}+{int((y[tr] == 0).sum())}, test real {int((h[yt == 1] >= t).sum())}"
              f"/{int((yt == 1).sum())}, false {int((h[yt == 0] >= t).sum())}/{int((yt == 0).sum())}, test scores real "
              + " ".join(f"{x:.2f}" for x in h[yt == 1]) + ", top false " + " ".join(f"{x:.2f}" for x in sorted(h[yt == 0])[-3:]))
    final = train(F, y)
    np.savez(o.out, **final)
    print("written", o.out)


if __name__ == "__main__":
    main()
