"""PDF → blocks, tables and figures: the raw material the model reasons over.

Text is grouped into blocks by code (same baseline, aligned, close lines, same dominant
style) so the model classifies and orders blocks by id instead of rewriting text: the
words of the output always come from the source PDF. Code also decides what is page
decoration (printer marks, running headers, page numbers, text inside charts), and a
layout-based reading order (XY-cut) is given to the model as a starting point.
"""
import re
from collections import Counter
from dataclasses import dataclass, field, asdict

import pdfplumber

BOLD_HINTS = ("bold", "black", "heavy", "semibold", "demi")
CID_RE = re.compile(r"\(cid:\d+\)")
MARKER_RE = re.compile(r"^(•|▪|◦|‣|●|■|□|–|-|\*|\d{1,2}[.)]|[a-z][.)])$")
BULLET_RE = re.compile(r"^(•|▪|◦|‣|●|■|□|–|-|\*|\d{1,2}[.)])\s")
TERMINAL_RE = re.compile(r"[.!?:;»\"”)]$")
# bullets drawn with symbol fonts come out as many different characters; they are all read as "•"
BULLET_SYMBOLS = set("•▪▫◦‣●○■□█▌▶►▸▹➤➢➔✓✔◆◇♦❖❯›»·") | {chr(c) for c in range(0xE000, 0xF900)}
PAGE_NUMBER_RE = re.compile(r"^(page\s*)?\d{1,4}(\s*(/|of|sur)\s*\d{1,4})?$", re.I)


@dataclass
class Block:
    id: str
    page: int
    x0: float
    top: float
    x1: float
    bottom: float
    size: float
    bold: bool
    italic: bool
    text: str
    order: int = 0
    role: str = ""          # "" | "running" (header/footer repeated on pages) | "page_number"


@dataclass
class TableRegion:
    id: str
    page: int
    bbox: tuple
    rows: list
    order: int = 0
    source: str = "ruled"   # "ruled" (drawn lines) | "aligned" (columns of text)
    header_hint: bool = False


@dataclass
class ImageRegion:
    id: str
    page: int
    bbox: tuple
    order: float = 0
    kind: str = "raster"    # "raster" | "vector" (chart or drawing made of lines and curves)
    text: str = ""          # words found inside the figure (axis labels, legends), kept for the description


@dataclass
class Extracted:
    source: str
    pages: list = field(default_factory=list)       # [(width, height)]
    blocks: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    images: list = field(default_factory=list)
    tagged: bool = False
    dropped_words: int = 0                           # printer marks outside the trim box
    rotated_words: int = 0                           # vertical text (photo credits, side labels), kept out of the flow

    def to_dict(self):
        return asdict(self)


def _center_inside(obj, bbox, pad=1.0):
    x0, top, x1, bottom = bbox
    cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
    return x0 - pad <= cx <= x1 + pad and top - pad <= cy <= bottom + pad


def _word_style(word):
    name = (word.get("fontname") or "").lower()
    return any(h in name for h in BOLD_HINTS), ("italic" in name or "oblique" in name)


# ---------- lines and segments ----------

def _lines(words):
    """Group words into visual lines by vertical centre. Glyph boxes differ between fonts
    (a bullet in a symbol font sits lower than the text), so baselines are not compared
    directly. Words much smaller than the line (footnote marks) and lone symbols join the
    line they sit in; a huge word (drop cap, chapter number) does not swallow lines."""
    lines = []
    for w in sorted(words, key=lambda w: ((w["top"] + w["bottom"]) / 2, w["x0"])):
        size = w.get("size", 10)
        cw = (w["top"] + w["bottom"]) / 2
        symbol = w["text"] in BULLET_SYMBOLS or (len(CID_RE.sub("•", w["text"])) <= 2 and not w["text"].isalnum())
        best = None
        for ln in reversed(lines[-8:]):
            small = min(size, ln["size"])
            same = abs(cw - ln["center"]) <= 0.35 * small and small >= 0.5 * max(size, ln["size"])
            script = size <= 0.8 * ln["size"] and ln["top"] - 1 <= w["top"] and w["bottom"] <= ln["bottom"] + 0.3 * ln["size"]
            inside = symbol and ln["top"] - 2 <= cw <= ln["bottom"] + 2
            if same or script or inside:
                best = ln
                break
        if best is None:
            best = {"center": cw, "top": w["top"], "bottom": w["bottom"], "size": size, "words": []}
            lines.append(best)
        best["words"].append(w)
        best["top"], best["bottom"] = min(best["top"], w["top"]), max(best["bottom"], w["bottom"])
    return sorted(lines, key=lambda ln: (ln["center"], min(w["x0"] for w in ln["words"])))


def _segment(ws):
    chars = sum(len(w["text"]) for w in ws) or 1
    bold = sum(len(w["text"]) for w in ws if _word_style(w)[0]) / chars > 0.5
    italic = sum(len(w["text"]) for w in ws if _word_style(w)[1]) / chars > 0.5
    sizes = sorted(round(w.get("size", 10), 1) for w in ws for _ in w["text"])
    text = " ".join("•" if (w["text"] in BULLET_SYMBOLS or CID_RE.fullmatch(w["text"])) else w["text"] for w in ws)
    return {"x0": min(w["x0"] for w in ws), "x1": max(w["x1"] for w in ws),
            "top": min(w["top"] for w in ws), "bottom": max(w["bottom"] for w in ws),
            "size": sizes[len(sizes) // 2], "bold": bold, "italic": italic,
            "text": CID_RE.sub("•", text)}


def _gutters(words, width):
    """Vertical white strips between text columns, found on the whole page: a strip that
    almost no word crosses, with text on both sides. Narrow gutters are missed by the
    gap rule alone, which glues lines of two columns together."""
    if len(words) < 40:
        return []
    occ = [0] * (int(width) + 2)
    for w in words:
        for x in range(max(0, int(w["x0"])), min(len(occ), int(w["x1"]) + 1)):
            occ[x] += 1
    limit = max(1, int(0.01 * len(words)))
    runs, start = [], None
    for x in range(int(0.15 * width), int(0.85 * width)):
        if occ[x] <= limit:
            start = x if start is None else start
        elif start is not None:
            runs.append((start, x))
            start = None
    # a real gutter has several lines of text ending just left of it and starting just right of it
    def line_key(w):
        return round((w["top"] + w["bottom"]) / 6)

    gutters = []
    for a, b in runs:
        if b - a < 4:
            continue
        g = (a + b) / 2
        left_lines = {line_key(w) for w in words if a - 60 <= w["x1"] <= a + 1}
        right_lines = {line_key(w) for w in words if b - 1 <= w["x0"] <= b + 60}
        crossing = sum(1 for w in words if w["x0"] < g < w["x1"])
        if len(left_lines) >= 4 and len(right_lines) >= 4 and crossing <= limit:
            gutters.append(g)
    return gutters


def _segments(words, gutters=()):
    """Lines → rows of segments. A wide horizontal gap or a column gutter splits a line;
    a lone bullet or number is kept with the text that follows it."""
    rows = []
    for ln in _lines(words):
        ws = sorted(ln["words"], key=lambda w: w["x0"])
        groups, cur = [], [ws[0]]
        for w in ws[1:]:
            gap = w["x0"] - cur[-1]["x1"]
            crosses = any(cur[-1]["x1"] <= g <= w["x0"] for g in gutters)
            if crosses or gap > 2.5 * max(ln["size"], 6):
                groups.append(cur)
                cur = []
            cur.append(w)
        groups.append(cur)
        merged = []
        for g in groups:
            prev = " ".join("•" if w["text"] in BULLET_SYMBOLS else w["text"] for w in merged[-1]) if merged else ""
            if merged and MARKER_RE.match(CID_RE.sub("•", prev).strip()):
                merged[-1] = merged[-1] + g
            else:
                merged.append(g)
        rows.append([_segment(g) for g in merged])
    return rows


# ---------- tables drawn without lines ----------

def _aligned_tables(rows, min_rows=3, min_cols=3):
    """Runs of consecutive rows with ≥3 segments whose column starts align. Multi-column
    body text also aligns, so a run is kept only if it holds numbers or has a bold header.
    The row just above the run is added as header when it sits over the same columns."""

    def aligned(a, b):
        xs_a = [s["x0"] for s in a]
        return sum(1 for s in b if any(abs(s["x0"] - x) < 8 for x in xs_a)) >= min(min_cols, len(b))

    runs, run = [], []
    for idx, row in enumerate(rows):
        if len(row) >= min_cols and (not run or (aligned(rows[run[0]], row)
                                                and row[0]["top"] - rows[run[-1]][0]["bottom"] < 3 * row[0]["size"])):
            run.append(idx)
        else:
            if len(run) >= min_rows:
                runs.append(run)
            run = [idx] if len(row) >= min_cols else []
    if len(run) >= min_rows:
        runs.append(run)

    out = []
    for run in runs:
        body = [rows[i] for i in run]
        segs = [s for row in body for s in row]
        digits = sum(1 for s in segs if re.search(r"\d", s["text"])) / len(segs)
        bold_header = all(s["bold"] for s in body[0])
        if not (digits >= 0.25 or bold_header):
            continue
        x_lo, x_hi = min(s["x0"] for s in segs), max(s["x1"] for s in segs)
        header = False
        if run[0] > 0:
            above = rows[run[0] - 1]
            close = body[0][0]["top"] - above[0]["bottom"] < 3 * body[0][0]["size"]
            within = all(x_lo - 12 <= s["x0"] and s["x1"] <= x_hi + 12 for s in above)
            if len(above) >= 2 and close and within:
                body.insert(0, above)
                segs = above + segs
                header = True
        cols = sorted({round(s["x0"]) for s in body[-1]})
        grid = []
        for row in body:
            cells = [""] * len(cols)
            for s in row:
                fits = [i for i, c in enumerate(cols) if c <= s["x0"] + 8]
                j = fits[-1] if fits else 0
                cells[j] = (cells[j] + " " + s["text"]).strip()
            grid.append(cells)
        bbox = (min(s["x0"] for s in segs), min(s["top"] for s in segs), max(s["x1"] for s in segs),
                max(s["bottom"] for s in segs))
        out.append((bbox, grid, segs, header or bold_header))
    return out


# ---------- charts and drawings made of vector graphics ----------

def _vector_figures(page, words, avoid):
    """Clusters of lines/curves/rects with little text are charts or drawings: their words
    (axis values, legends) must not be read as body text or headings."""
    W, H = float(page.width), float(page.height)
    objs = []
    for kind in ("curves", "lines", "rects"):
        for o in getattr(page, kind):
            w, h = o["x1"] - o["x0"], o["bottom"] - o["top"]
            if w * h > 0.5 * W * H or (kind != "curves" and (w > 0.6 * W or h > 0.6 * H)):
                continue        # page backgrounds and long separator rules
            objs.append((kind, o["x0"], o["top"], o["x1"], o["bottom"]))
    if len(objs) < 6:
        return []
    parent = list(range(len(objs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pad = 6
    order = sorted(range(len(objs)), key=lambda i: objs[i][1])
    for a_i, a in enumerate(order):
        for b in order[a_i + 1:]:
            if objs[b][1] > objs[a][3] + pad:
                break
            if objs[b][2] <= objs[a][4] + pad and objs[a][2] <= objs[b][4] + pad:
                parent[find(a)] = find(b)
    clusters = {}
    for i in range(len(objs)):
        clusters.setdefault(find(i), []).append(objs[i])
    figures = []
    for members in clusters.values():
        bbox = (min(m[1] for m in members), min(m[2] for m in members),
                max(m[3] for m in members), max(m[4] for m in members))
        area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
        if len(members) < 6 or area < 0.015 * W * H:
            continue
        if any(not (bbox[2] < a[0] or a[2] < bbox[0] or bbox[3] < a[1] or a[3] < bbox[1]) for a in avoid):
            continue
        inside = [w for w in words if _center_inside(w, bbox)]
        curves = sum(1 for m in members if m[0] == "curves")
        if curves or (len(members) >= 10 and len(inside) <= 25):
            figures.append((bbox, inside))
    return figures


# ---------- blocks ----------

def _body_size(segments):
    """Most common text size, weighted by characters: the size of running text."""
    sizes = Counter()
    for s in segments:
        sizes[round(s["size"])] += len(s["text"])
    return sizes.most_common(1)[0][0] if sizes else 10


def _blocks(segments):
    """Segments → blocks: same style, horizontally overlapping, vertically close, and no
    paragraph break. A break is: a sentence ending on a short line, a first-line indent,
    or a line ending well before the margin followed by a capitalised line (stacked
    phrases such as an outline or a list without bullets)."""
    blocks = []
    body = _body_size(segments)
    for s in sorted(segments, key=lambda s: (s["top"], s["x0"])):
        target = None
        is_body = s["size"] <= body + 0.6 and not s["bold"]
        if not BULLET_RE.match(s["text"]):
            for b in reversed(blocks[-12:]):
                same_style = abs(b["size"] - s["size"]) < 0.6 and b["bold"] == s["bold"] and b["italic"] == s["italic"]
                overlap = min(b["x1"], s["x1"]) - max(b["x0"], s["x0"]) > 0
                gap = s["top"] - b["bottom"]
                if not (same_style and overlap and -1 <= gap <= 0.9 * s["size"]):
                    continue
                continues = s["text"][:1].islower()
                ended = TERMINAL_RE.search(b["last_text"]) is not None
                width = max(b["x1"], s["x1"]) - b["x0"]
                short = b["last_x1"] < max(b["x1"], s["x1"]) - 2.5 * s["size"]
                very_short = b["last_x1"] < max(b["x1"], s["x1"]) - 0.25 * width
                indented = s["x0"] > b["x0"] + 1.2 * s["size"]
                # stacked short lines split only in running text: a title wraps on short lines too
                if not continues and ((ended and (short or indented)) or (is_body and very_short)):
                    break
                target = b
                break
        if target:
            target["text"] += " " + s["text"]
            target["x0"], target["x1"] = min(target["x0"], s["x0"]), max(target["x1"], s["x1"])
            target["bottom"] = max(target["bottom"], s["bottom"])
            target["last_x1"], target["last_text"] = s["x1"], s["text"]
            target["lines"] += 1
        else:
            nb = dict(s)
            nb["last_x1"], nb["last_text"], nb["lines"] = s["x1"], s["text"], 1
            blocks.append(nb)
    for b in blocks:
        b["text"] = re.sub(r"(\w)- (\w)", r"\1\2", b["text"])
    return blocks


# ---------- reading order (XY-cut) ----------

def _xy_cut(items):
    """items: (key, x0, top, x1, bottom). Recursive XY-cut: split on vertical gutters
    (columns) or horizontal gaps; returns keys in reading order."""
    if len(items) <= 1:
        return [i[0] for i in items]

    def gaps(lo, hi):
        spans = sorted((i[lo], i[hi]) for i in items)
        cur_end, cuts = spans[0][1], []
        for a, b in spans[1:]:
            if a > cur_end:
                cuts.append((cur_end, a))
            cur_end = max(cur_end, b)
        return cuts

    height = max(i[4] for i in items) - min(i[2] for i in items) or 1

    def cover(part):
        return (max(i[4] for i in part) - min(i[2] for i in part)) / height if part else 0

    for g0, g1 in sorted(gaps(1, 3), key=lambda g: g[0] - g[1]):
        if g1 - g0 < 8:
            continue
        left = [i for i in items if i[3] <= g0 + 0.5]
        right = [i for i in items if i[1] >= g1 - 0.5]
        if left and right and cover(left) > 0.3 and cover(right) > 0.3:
            return _xy_cut(left) + _xy_cut(right)
    hcuts = gaps(2, 4)
    if hcuts:
        g0, g1 = max(hcuts, key=lambda g: g[1] - g[0])
        top = [i for i in items if i[4] <= g0 + 0.5]
        bottom = [i for i in items if i[2] >= g1 - 0.5]
        if top and bottom:
            return _xy_cut(top) + _xy_cut(bottom)
    return [i[0] for i in sorted(items, key=lambda i: (i[2], i[1]))]


# ---------- page decoration ----------

def _trim_box(page):
    """TrimBox in pdfplumber coordinates, if the page has one smaller than the media box.
    Text outside it (crop marks, file names, print dates) is printer decoration."""
    trim = page.page_obj.attrs.get("TrimBox")
    if not trim:
        return None
    try:
        trim = [float(v) for v in (trim.resolve() if hasattr(trim, "resolve") else trim)]
    except (TypeError, ValueError):
        return None
    mb = [float(v) for v in page.mediabox]
    box = (trim[0] - mb[0], mb[3] - trim[3], trim[2] - mb[0], mb[3] - trim[1])
    if (box[2] - box[0]) * (box[3] - box[1]) > 0.98 * float(page.width) * float(page.height):
        return None
    return box


def _mark_roles(ex):
    """Running headers/footers: short text in the top/bottom margin that repeats on several
    pages (digits ignored). Page numbers: a lone number in the margins."""
    def key(b):
        return re.sub(r"\d+", "#", b.text.lower()).strip()

    margin = {}
    for b in ex.blocks:
        h = ex.pages[b.page - 1][1]
        if (b.bottom < 0.1 * h or b.top > 0.9 * h) and len(b.text) < 120:
            margin.setdefault(key(b), set()).add(b.page)
    repeated = {k for k, pages in margin.items() if len(pages) >= max(2, min(3, len(ex.pages) // 2))}
    for b in ex.blocks:
        h = ex.pages[b.page - 1][1]
        in_margin = b.bottom < 0.1 * h or b.top > 0.9 * h
        if in_margin and PAGE_NUMBER_RE.match(b.text.strip()):
            b.role = "page_number"
        elif in_margin and key(b) in repeated:
            b.role = "running"


def extract(path):
    ex = Extracted(source=str(path))
    with pdfplumber.open(path) as pdf:
        ex.tagged = "StructTreeRoot" in pdf.doc.catalog
        for pno, page in enumerate(pdf.pages, start=1):
            ex.pages.append((float(page.width), float(page.height)))
            page_tables, page_blocks, page_images = [], [], []

            words = page.extract_words(extra_attrs=["fontname", "size"], keep_blank_chars=False)
            trim = _trim_box(page)
            if trim:
                kept = [w for w in words if _center_inside(w, trim)]
                ex.dropped_words += len(words) - len(kept)
                words = kept

            upright = [w for w in words if w.get("upright", True)]
            ex.rotated_words += len(words) - len(upright)
            words = upright

            boxes = []
            for t in page.find_tables():
                rows = [[(c or "").replace("\n", " ").strip() for c in row] for row in t.extract()]
                cells = [c for r in rows for c in r]
                filled = sum(1 for c in cells if c) / max(1, len(cells))
                area = (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1]) / (float(page.width) * float(page.height))
                # grids of lines that hold no text (logos, decorative patterns) are not tables
                if len(rows) >= 2 and max(len(r) for r in rows) >= 2 and filled >= 0.3 and area >= 0.003:
                    page_tables.append(TableRegion(f"t{len(ex.tables) + len(page_tables) + 1}", pno,
                                                   tuple(round(v, 1) for v in t.bbox), rows))
                    boxes.append(t.bbox)
            words = [w for w in words if not any(_center_inside(w, b) for b in boxes)]

            for bbox, inside in _vector_figures(page, words, boxes):
                page_images.append(ImageRegion(f"i{len(ex.images) + len(page_images) + 1}", pno,
                                               tuple(round(v, 1) for v in bbox), kind="vector",
                                               text=" ".join(w["text"] for w in inside)))
                ids = {id(w) for w in inside}
                words = [w for w in words if id(w) not in ids]
            W, H = float(page.width), float(page.height)
            for im in page.images:
                box = (max(0.0, im["x0"]), max(0.0, im["top"]), min(W, im["x1"]), min(H, im["bottom"]))
                if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                    continue
                page_images.append(ImageRegion(f"i{len(ex.images) + len(page_images) + 1}", pno,
                                               tuple(round(v, 1) for v in box)))

            rows = _segments(words, _gutters(words, page.width))
            used = set()
            for bbox, grid, segs, header in _aligned_tables(rows):
                page_tables.append(TableRegion(f"t{len(ex.tables) + len(page_tables) + 1}", pno,
                                               tuple(round(v, 1) for v in bbox), grid, source="aligned",
                                               header_hint=header))
                used.update(id(s) for s in segs)
            segments = [s for row in rows for s in row if id(s) not in used]
            for b in _blocks(segments):
                page_blocks.append(Block(id=f"p{pno}b{len(page_blocks) + 1}", page=pno, x0=round(b["x0"], 1),
                                         top=round(b["top"], 1), x1=round(b["x1"], 1), bottom=round(b["bottom"], 1),
                                         size=b["size"], bold=b["bold"], italic=b["italic"], text=b["text"]))

            items = ([(b.id, b.x0, b.top, b.x1, b.bottom) for b in page_blocks]
                     + [(t.id, t.bbox[0], t.bbox[1], t.bbox[2], t.bbox[3]) for t in page_tables])
            seq = _xy_cut(items)
            rank = {k: n for n, k in enumerate(seq)}
            for obj in page_blocks + page_tables:
                obj.order = rank.get(obj.id, 0)
            # a figure goes just before the first text item below its top edge that overlaps it horizontally
            pos = {i[0]: i for i in items}
            for im in page_images:
                after = [rank[k] for k in seq if pos[k][2] >= im.bbox[1] - 2
                         and min(pos[k][3], im.bbox[2]) - max(pos[k][1], im.bbox[0]) > 0]
                im.order = (min(after) - 0.5) if after else len(seq) + 0.5
            ex.blocks += page_blocks
            ex.tables += page_tables
            ex.images += page_images
    _mark_roles(ex)
    return ex
