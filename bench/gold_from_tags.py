"""Turn a correctly tagged PDF into a Legible-Bench ground truth.

The tags of a reference PDF (made by accessibility experts) describe its true
structure. Legible's extractor never reads tags, so we can score its rebuilt
structure against them: "strip the structure, rebuild it, compare".

Usage: .venv/bin/python -m bench.gold_from_tags bench/data/pdfua_ref
"""
import json
import sys
from pathlib import Path

import pdfplumber
from pdfplumber.structure import PDFStructTree
from pdfplumber.utils import extract_text

# pdfplumber chokes on some attribute dictionaries (e.g. a bare number); attributes are not needed here.
_orig_attrs = PDFStructTree._make_attributes


def _safe_attrs(self, obj, revision):
    try:
        return _orig_attrs(self, obj, revision)
    except (AttributeError, TypeError):
        return {}


PDFStructTree._make_attributes = _safe_attrs

CONTAINERS = {"Document", "Part", "Art", "Sect", "Div", "NonStruct", "BlockQuote", "Private", "Index", "TOC"}
PARAGRAPH_LIKE = {"P", "Caption", "Note", "Quote", "Code", "Formula", "BibEntry", "Lbl"}


def _keys(el, page=None):
    page = el.page_number or page
    out = [(page, m) for m in (el.mcids or [])]
    for c in el.children:
        out += _keys(c, page)
    return out


def build(pdf_path):
    with pdfplumber.open(pdf_path) as pdf:
        chars = {}
        for page in pdf.pages:
            for ch in page.chars:
                if ch.get("mcid") is not None:
                    chars.setdefault((page.page_number, ch["mcid"]), []).append(ch)

        def text(el):
            parts = [extract_text(chars.get(k, [])) for k in _keys(el)]
            return " ".join(" ".join(p.split()) for p in parts if p.strip())

        elements = []

        def walk(el):
            t = str(el.type)
            if t in ("H1", "H2", "H3", "H4", "H5", "H6", "H"):
                level = int(t[1]) if len(t) == 2 else 1
                tx = text(el)
                if tx:
                    elements.append({"type": "heading", "level": level, "text": tx})
            elif t == "L" or t == "TOC":
                items = []
                for li in el.children:
                    if str(li.type) in ("LI", "TOCI"):
                        body = [c for c in li.children if str(c.type) == "LBody"]
                        tx = " ".join(text(b) for b in body) if body else text(li)
                        if tx:
                            items.append(tx)
                    elif str(li.type) in ("L", "TOC"):
                        walk(li)
                if items:
                    elements.append({"type": "list", "ordered": False, "items": items})
            elif t == "Table":
                rows = []

                def collect_rows(node):
                    for c in node.children:
                        if str(c.type) == "TR":
                            rows.append([text(cell) for cell in c.children])
                        elif str(c.type) in ("THead", "TBody", "TFoot"):
                            collect_rows(c)
                collect_rows(el)
                if rows:
                    elements.append({"type": "table", "header_rows": 1, "rows": rows})
            elif t == "Figure":
                elements.append({"type": "figure", "alt": el.alt_text or ""})
            elif t in PARAGRAPH_LIKE:
                tx = text(el)
                if tx:
                    elements.append({"type": "paragraph", "text": tx})
            elif t in CONTAINERS or el.children:
                for c in el.children:
                    walk(c)
            else:
                tx = text(el)
                if tx:
                    elements.append({"type": "paragraph", "text": tx})

        for root in PDFStructTree(pdf):
            walk(root)
        lang = (pdf.doc.catalog.get("Lang") or b"").decode() if isinstance(pdf.doc.catalog.get("Lang"), bytes) else ""
    return {"source": str(pdf_path), "lang": lang[:2].lower(), "elements": elements}


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "bench/data/pdfua_ref")
    for pdf in sorted(folder.glob("*.pdf")):
        try:
            gold = build(pdf)
        except Exception as e:  # noqa: BLE001 — report and keep going
            print(f"{pdf.name:<42} IGNORÉ ({type(e).__name__}: {str(e)[:80]})")
            continue
        out = pdf.with_suffix("").with_suffix(".gold.json")
        out.write_text(json.dumps(gold, ensure_ascii=False, indent=1))
        kinds = {}
        for e in gold["elements"]:
            kinds[e["type"]] = kinds.get(e["type"], 0) + 1
        print(f"{pdf.name:<42} {kinds}")


if __name__ == "__main__":
    main()
