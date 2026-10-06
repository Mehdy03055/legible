"""PDF → blocks, tables and images: the raw material the model reasons over.

Text is grouped into blocks by code (same font, aligned, close lines) so the model
classifies and orders blocks by id instead of rewriting text: the words of the
output always come from the source PDF.
"""
from dataclasses import dataclass, field, asdict

import re

import pdfplumber

BOLD_HINTS = ("bold", "black", "heavy", "semibold", "demi")
CID_RE = re.compile(r"\(cid:\d+\)")
BULLET_RE = re.compile(r"^(•|▪|◦|‣|●|–|-|\*|\d{1,2}[.)])\s")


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


@dataclass
class TableRegion:
    id: str
    page: int
    bbox: tuple
    rows: list


@dataclass
class ImageRegion:
    id: str
    page: int
    bbox: tuple


@dataclass
class Extracted:
    source: str
    pages: list = field(default_factory=list)       # [(width, height)]
    blocks: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    images: list = field(default_factory=list)
    tagged: bool = False

    def to_dict(self):
        return asdict(self)


def _inside(word, bbox, pad=1.0):
    x0, top, x1, bottom = bbox
    return word["x0"] >= x0 - pad and word["x1"] <= x1 + pad and word["top"] >= top - pad and word["bottom"] <= bottom + pad


def _style(word):
    name = (word.get("fontname") or "").lower()
    return round(word.get("size", 0), 1), any(h in name for h in BOLD_HINTS), ("italic" in name or "oblique" in name)


def _segments(words):
    """Words → line segments. A wide horizontal gap splits a line (columns, table-like layouts)."""
    words = sorted(words, key=lambda w: (round(w["top"]), w["x0"]))
    rows, current = [], []
    for w in words:
        if current and abs(w["top"] - current[-1]["top"]) > 2.0:
            rows.append(current)
            current = []
        current.append(w)
    if current:
        rows.append(current)
    segments = []
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        seg = [row[0]]
        for w in row[1:]:
            gap = w["x0"] - seg[-1]["x1"]
            if gap > 2.5 * max(w.get("size", 10), 6):
                segments.append(seg)
                seg = []
            seg.append(w)
        segments.append(seg)
    out = []
    for seg in segments:
        size, bold, italic = _style(max(seg, key=lambda w: len(w["text"])))
        out.append({"x0": min(w["x0"] for w in seg), "x1": max(w["x1"] for w in seg),
                    "top": min(w["top"] for w in seg), "bottom": max(w["bottom"] for w in seg),
                    "size": size, "bold": bold, "italic": italic,
                    "text": CID_RE.sub("•", " ".join(w["text"] for w in seg))})
    return out


def _blocks(segments):
    """Line segments → blocks: same style, horizontally overlapping, vertically close."""
    blocks = []
    for s in sorted(segments, key=lambda s: (s["top"], s["x0"])):
        target = None
        starts_item = bool(BULLET_RE.match(s["text"]))
        for b in ([] if starts_item else reversed(blocks[-12:])):
            same_style = abs(b["size"] - s["size"]) < 0.6 and b["bold"] == s["bold"] and b["italic"] == s["italic"]
            overlap = min(b["x1"], s["x1"]) - max(b["x0"], s["x0"]) > 0
            gap = s["top"] - b["bottom"]
            if same_style and overlap and -1 <= gap <= 0.9 * s["size"]:
                target = b
                break
        if target:
            target["text"] += " " + s["text"]
            target["x0"], target["x1"] = min(target["x0"], s["x0"]), max(target["x1"], s["x1"])
            target["bottom"] = max(target["bottom"], s["bottom"])
        else:
            blocks.append(dict(s))
    return blocks


def extract(path):
    ex = Extracted(source=str(path))
    with pdfplumber.open(path) as pdf:
        root = pdf.doc.catalog
        ex.tagged = "StructTreeRoot" in root or b"StructTreeRoot" in str(root).encode()
        for pno, page in enumerate(pdf.pages, start=1):
            ex.pages.append((float(page.width), float(page.height)))
            table_boxes = []
            for t in page.find_tables():
                rows = [[(c or "").replace("\n", " ").strip() for c in row] for row in t.extract()]
                if len(rows) >= 2 and max(len(r) for r in rows) >= 2:
                    tid = f"t{len(ex.tables) + 1}"
                    ex.tables.append(TableRegion(tid, pno, tuple(round(v, 1) for v in t.bbox), rows))
                    table_boxes.append(t.bbox)
            words = page.extract_words(extra_attrs=["fontname", "size"], keep_blank_chars=False)
            words = [w for w in words if not any(_inside(w, b) for b in table_boxes)]
            for b in _blocks(_segments(words)):
                ex.blocks.append(Block(id=f"p{pno}b{len([x for x in ex.blocks if x.page == pno]) + 1}", page=pno,
                                       x0=round(b["x0"], 1), top=round(b["top"], 1), x1=round(b["x1"], 1),
                                       bottom=round(b["bottom"], 1), size=b["size"], bold=b["bold"],
                                       italic=b["italic"], text=b["text"]))
            for im in page.images:
                iid = f"i{len(ex.images) + 1}"
                ex.images.append(ImageRegion(iid, pno, (round(im["x0"], 1), round(im["top"], 1),
                                                        round(im["x1"], 1), round(im["bottom"], 1))))
    return ex
