"""Step photos for any site (HANDOFF §12af): which <img> of the page goes with which step, with no per-site rule.

find(page, texts) -> per step, the page's image URLs (relative as written), [] where nothing is sure.
1) Text <-> DOM alignment: the page's visible text becomes one list of normalised words; each step is placed where most of its
   4-word shingles fall, in order. An image goes to a step when its closest ancestor with text holds that step's text and no
   other step's (GialloZafferano blocks, WP Recipe Maker <li>, Tasty, Benedetta's div.step, a <p> with the text and the photo).
   An image between two steps (its ancestor holds several: a flat run of <p> like misya's) goes to the step on the side the
   page itself uses, learned from the sure images (photo after its text, or before) and only if almost no other text sits
   between; with no sure image, or mixed evidence, it is dropped (a finished-dish photo after the list is not a step).
2) A run of N images numbered 1..N (alt, title or file name) with almost no text between, N = number of steps: in order.
Lazy loading: data-src, data-lazy-src, data-original, srcset/data-srcset (the smallest >= 800 w, else the largest),
<picture><source>, <noscript>. Dropped: icons, avatars, logos, sprites, ads, tracking pixels, SVG, images under ~200 px,
an image found in two or more steps. Better no photo than the photo of another step.
Standard library only (html.parser). Measured on the real pages in tests/fixtures (§12af).
"""
import html.parser
import re
import unicodedata

N = 4  # shingle length in words
MIN_COVER = 0.5  # share of a step's shingles that must fall in its window (the JSON-LD and the page differ a little)
GAP_WORDS = 3  # other words allowed between a step and a photo outside its node
JUMP = 150  # words between two consecutive steps beyond which they are probably not the same copy of the recipe
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "param"}
FLOW = {"p", "span", "a", "strong", "em", "b", "i", "u", "font", "small", "label", "h1", "h2", "h3", "h4", "h5", "h6"}  # text containers, not step containers
SKIP = {"script", "style", "template", "svg", "iframe", "button", "select", "textarea", "title", "math"}  # their text is not the page's (all need an end tag; <head> does not)
_BAD = re.compile(r"icon|avatar|gravatar|logo|sprite|emoji|badge|banner|pixel|spacer|placeholder|blank\.|tracking|"
                  r"(?:^|[/_.-])ads?(?:[/_.-]|$)|advert|adserver|doubleclick|share|social|facebook|pinterest|whatsapp|"
                  r"\.svg(?:$|\?)|1x1|loader|loading\.gif", re.I)
_BAD_BOX = re.compile(r"(?:^|[\s_-])(?:adv?|ads|advert\w*|banner|share|sharing|social|author|avatar|comments?|related|"
                      r"correlat\w*|widget|newsletter|breadcrumbs?)(?:$|[\s_-])", re.I)
_DIMS = re.compile(r"-(\d{2,4})x(\d{2,4})\.\w+(?:$|\?)")


def words(s):
    s = re.sub(r"(?<=[a-zà-ÿ])(?=[A-Z])", " ", s)  # JSON-LD glues lines: "appassireCoprite"
    s = unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", s)


def _best(srcset):
    """(url, width) candidates of a srcset ("u 800w, v 2x")."""
    out = []
    for part in re.split(r",\s+(?=\S)", srcset.strip()):
        bits = part.split()
        if not bits or bits[0].startswith("data:"):
            continue
        d = bits[1] if len(bits) > 1 else "1x"
        w = int(d[:-1]) if d[:-1].isdigit() and d.endswith("w") else int(float(d[:-1]) * 500) if re.fullmatch(r"\d+(?:\.\d+)?x", d) else 500
        out.append((bits[0], w))
    return out


def _px(v):
    m = re.match(r"\s*(\d+)", v or "")
    return int(m.group(1)) if m else None


class _Page(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.words, self.imgs, self.stack, self.nodes, self._sources = [], [], [], [], []
        self._skip, self._depth = None, 0  # inside <svg>…</svg> & co.: only that tag is counted, an unclosed <p> in it cannot swallow the page

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if self._skip:
            self._depth += tag == self._skip
            return
        if tag in SKIP:
            self._skip, self._depth = tag, 1
            return
        if tag == "source" and any(n.tag == "picture" for n in self.stack[-2:]):
            self._sources += _best(a.get("data-srcset") or a.get("srcset") or "")
        elif tag == "img":
            self._img(a)
        if tag in VOID:
            return
        if tag in ("p", "li") and self.stack:  # the browser closes an open <p>/<li> here
            k = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i].tag in (tag, "ul", "ol", "div")), None)
            if k is not None and self.stack[k].tag == tag:
                self._close(k)
        self.stack.append(_Node(tag, a, len(self.words)))
        self.nodes.append(self.stack[-1])
        if tag == "picture":
            self._sources = []

    def handle_endtag(self, tag):
        if self._skip:
            self._depth -= tag == self._skip
            self._skip = self._skip if self._depth else None
            return
        for i in range(len(self.stack) - 1, max(-1, len(self.stack) - 12), -1):
            if self.stack[i].tag == tag:
                self._close(i)
                return

    def _close(self, i):
        for n in self.stack[i:]:
            n.end = len(self.words)
        del self.stack[i:]

    def handle_data(self, data):
        if not self._skip:
            self.words += words(data)

    def _img(self, a):
        cands = [c for k in ("data-lazy-srcset", "data-srcset", "srcset") for c in _best(a.get(k) or "")]
        if any(n.tag == "picture" for n in self.stack[-2:]):
            cands += self._sources
        plain = next((a[k].strip() for k in ("data-lazy-src", "data-src", "data-original", "src")
                      if a.get(k, "").strip() and not a[k].strip().startswith("data:") and not _BAD.search(a[k])), None)
        big = [c for c in cands if c[1] >= 800]
        url = min(big, key=lambda c: c[1])[0] if big else plain or (max(cands, key=lambda c: c[1])[0] if cands else None)
        if not url or _BAD.search(url) or any(_BAD.search(a.get(k, "")) for k in ("class", "id", "alt")):
            return
        if any(_BAD_BOX.search(n.attrs.get("class", "") + " " + n.attrs.get("id", "")) for n in self.stack[-3:]):
            return
        w, h = _px(a.get("width")), _px(a.get("height"))
        m = _DIMS.search(url)
        if m and not big:
            w, h = int(m.group(1)), int(m.group(2))
        if (w and w < 200) or (h and h < 80) or (cands and max(c[1] for c in cands) < 200):
            return
        label = " ".join([a.get("alt", ""), a.get("title", ""), url.rsplit("/", 1)[-1]])
        self.imgs.append(_Img(url, len(self.words), list(self.stack), label))


class _Node:
    __slots__ = ("tag", "attrs", "start", "end")

    def __init__(self, tag, attrs, start):
        self.tag, self.attrs, self.start, self.end = tag, attrs, start, None


class _Img:
    __slots__ = ("url", "pos", "anc", "label")

    def __init__(self, url, pos, anc, label):
        self.url, self.pos, self.anc, self.label = url, pos, anc, label


def _candidates(page_words, texts):
    """Per step, the places its text could be: [(share of its shingles found there, start, end)], best first, none overlapping."""
    index = {}
    for i in range(len(page_words) - N + 1):
        index.setdefault(tuple(page_words[i:i + N]), []).append(i)
    out = []
    for t in texts:
        w = words(t)
        n = min(N, len(w))
        if n < 3:  # two words are not a place
            out.append([])
            continue
        sh = [tuple(w[k:k + n]) for k in range(len(w) - n + 1)]
        hits = sorted((p, k) for k, s in enumerate(sh) for p in (index.get(s, ()) if n == N else _scan(page_words, s)))
        wins, width, j = [], len(w) * 3 // 2 + 10, 0
        for i in range(len(hits)):  # sliding window over the hit positions
            while hits[i][0] - hits[j][0] > width:
                j += 1
            ks = {k for _, k in hits[j:i + 1]}
            if len(ks) >= max(MIN_COVER * len(sh), min(3, len(sh))):  # and 3 shingles at least: a short step is easily found by chance
                d = sorted(q - k for q, k in hits[j:i + 1])[(i - j) // 2]  # where the step starts if its words run in order
                run = [q for q, k in hits[j:i + 1] if abs(q - k - d) <= 15]  # stray shingles (a phrase repeated in the next step) left out
                wins.append((len(ks) / len(sh), min(run), max(run) + n))
        got = []
        for c in sorted(wins, key=lambda c: (-c[0], c[1])):
            if all(c[2] <= g[1] or c[1] >= g[2] for g in got):
                got.append(c)
        out.append(got[:8])
    return out


def _align(cands, skip=None):
    """[(start, end) or None] per step: places in page order that hold the most text; a jump of more than JUMP words between
    two steps costs 1.5 steps (the steps of one copy stay together). skip: a (start, end) region not to use."""
    nodes = sorted(((i, c) for i, cs in enumerate(cands) for c in cs if not (skip and c[1] < skip[1] and c[2] > skip[0])),
                   key=lambda x: (x[0], x[1][1]))
    best = []
    for a, (i, c) in enumerate(nodes):
        sc, prev = c[0], None
        for b in range(a):
            j, d = nodes[b]
            if j < i and d[2] <= c[1] + N:  # a shared word or two at the seam
                s = best[b][0] + c[0] - (1.5 if c[1] - d[2] > JUMP else 0)
                if s > sc:
                    sc, prev = s, b
        best.append((sc, prev))
    spans = [None] * len(cands)
    a = max(range(len(best)), key=lambda k: best[k][0], default=None)
    end = None
    while a is not None:
        i, c = nodes[a]
        spans[i] = (c[1], min(c[2], end) if end is not None else c[2])
        end, a = c[1], best[a][1]
    return spans


def _scan(page_words, s):
    return [i for i in range(len(page_words) - len(s) + 1) if tuple(page_words[i:i + len(s)]) == s]


def find(page, texts):
    p = _Page()
    p.feed(page)
    p.close()
    for n in p.nodes:
        n.end = len(p.words) if n.end is None else n.end
    cands = _candidates(p.words, texts)
    spans = _align(cands)
    out = _photos(p, spans)
    placed = [s for s in spans if s]
    if placed:  # a second copy of the steps elsewhere (the article around a recipe card) may be the one with the photos
        other = _align(cands, (placed[0][0], placed[-1][1]))
        if sum(map(bool, other)) * 5 >= len(texts) * 3:
            alt = _photos(p, other)
            if sum(map(bool, alt)) > sum(map(bool, out)):
                out = alt
    if not any(out):
        out = _numbered(p.imgs, len(texts)) or out
    return _tidy(out)


def _photos(p, spans):
    """Per step, the images that go with it given where each step's text is."""
    out = [[] for _ in spans]
    placed = [(i, s) for i, s in enumerate(spans) if s]
    if not placed:
        return out
    lo, hi = placed[0][1][0], placed[-1][1][1]
    box = min((n for n in p.nodes if n.start <= lo and n.end >= hi), key=lambda n: n.end - n.start, default=None)  # the steps' container
    flow, votes = [], []
    for img in p.imgs:
        step = None
        for n in reversed(img.anc[-7:]):  # the closest ancestor with text decides
            hit = [(i, min(n.end, s[1]) - max(n.start, s[0])) for i, s in placed if min(n.end, s[1]) > max(n.start, s[0])]
            if not hit:
                continue  # no text (a <picture>) or only a caption: one level up
            if len(hit) == 1 and n.tag not in FLOW and hit[0][1] * 2 >= n.end - n.start:  # a block holding one step, mostly
                step = hit[0][0]
            break
        if step is not None:
            out[step].append(img)
        elif box is not None and box in img.anc:  # in the flow of the steps (a run of <p>): judged by position
            flow.append(img)
    pending = []
    for img in flow:
        inside = [i for i, s in placed if s[0] < img.pos < s[1]]
        after = [i for i, s in placed if 0 <= img.pos - s[1] <= GAP_WORDS]  # right after the end of a step
        before = [i for i, s in placed if 0 <= s[0] - img.pos <= GAP_WORDS]  # right before the start of one
        if inside:
            out[inside[0]].append(img)
        elif after and before:
            pending.append((img, after[-1], before[0]))  # between two steps: the page's habit decides
        elif after or before:
            votes.append("after" if after else "before")
            pending.append((img, after[-1] if after else None, before[0] if before else None))
    if len(set(votes)) == 1:  # every photo with a clear side agrees; mixed or no evidence: the photos between steps are dropped
        for img, a, b in pending:
            k = a if votes[0] == "after" else b
            if k is not None:
                out[k].append(img)
    return [sorted(step, key=lambda i: i.pos) for step in out]


def _numbered(imgs, n):
    """A run of n images numbered 1..n, almost no text between them."""
    runs, run = [], []
    for img in imgs:
        if run and img.pos - run[-1].pos > GAP_WORDS:
            runs.append(run)
            run = []
        run.append(img)
    runs.append(run)
    for run in runs:
        uniq = list({_key(i.url): i for i in run}.values())
        if n > 1 and len(uniq) == n and all(re.search(rf"(?<!\d)0?{k + 1}(?!\d)", i.label) for k, i in enumerate(uniq)):
            return [[i] for i in uniq]
    return None


def _key(url):
    """One photo whatever its size or format: "a-300x200.jpg", "a.webp" (the <picture>) and "a.jpg" (its <noscript>) are the same."""
    return re.sub(r"(?:-\d{2,4}x\d{2,4})?\.\w+$", "", url.split("?")[0])


def _tidy(out):
    """URLs per step, size variants of one photo merged; a photo in two or more steps is nobody's."""
    keys = [list(dict.fromkeys(_key(i.url) for i in step)) for step in out]
    count = {}
    for ks in keys:
        for k in ks:
            count[k] = count.get(k, 0) + 1
    res = []
    for step, ks in zip(out, keys):
        first = {}
        for i in step:
            first.setdefault(_key(i.url), i.url)
        res.append([first[k] for k in ks if count[k] == 1])
    return res
