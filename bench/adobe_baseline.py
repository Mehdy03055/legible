"""Baseline: Adobe PDF Services Auto-Tag, scored with the same Legible-Bench metrics.

Reference PDFs are stripped of their tags first, so Adobe starts from the same
untagged document Legible sees. Adobe's tagged output is read back with the same
tag reader as the expert ground truth (bench.gold_from_tags), then scored.

Free tier: 500 transactions/month, Auto-Tag = 10 per page → about 50 pages.
Usage: .venv/bin/python -m bench.adobe_baseline [name ...]
"""
import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv
from pypdf import PdfReader, PdfWriter

from bench.eval import fair_scores, gold_units, score
from bench.gold_from_tags import build
from legible.validate import verapdf

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
API = "https://pdf-services.adobe.io"
DEFAULT = ["PDFUA-Ref-2-02_Invoice", "PDFUA-Ref-2-03_AcademicAbstract", "PDFUA-Ref-2-04_Presentation",
           "PDFUA-Ref-2-06_Brochure", "PDFUA-Ref-2-10_Form", "PDFUA-Ref-2-05_BookChapter-german",
           "synth_000", "synth_001", "synth_002_2col", "synth_003", "synth_004", "synth_005_2col"]


def strip_tags(src, dst):
    """Remove the structure tree so the document is untagged (the marked-content markers left in
    the content streams are ignored without a tree)."""
    w = PdfWriter(clone_from=str(src))
    root = w._root_object
    for key in ("/StructTreeRoot", "/MarkInfo"):
        if key in root:
            del root[key]
    for page in w.pages:
        if "/StructParents" in page:
            del page["/StructParents"]
    with open(dst, "wb") as f:
        w.write(f)


class Adobe:
    def __init__(self):
        cid, secret = os.environ["ADOBE_CLIENT_ID"], os.environ["ADOBE_CLIENT_SECRET"]
        r = httpx.post(f"{API}/token", data={"client_id": cid, "client_secret": secret}, timeout=30)
        r.raise_for_status()
        self.h = {"Authorization": f"Bearer {r.json()['access_token']}", "x-api-key": cid}

    def autotag(self, pdf, out):
        r = httpx.post(f"{API}/assets", headers={**self.h, "Content-Type": "application/json"},
                       json={"mediaType": "application/pdf"}, timeout=60)
        r.raise_for_status()
        asset = r.json()
        httpx.put(asset["uploadUri"], content=Path(pdf).read_bytes(),
                  headers={"Content-Type": "application/pdf"}, timeout=300).raise_for_status()
        r = httpx.post(f"{API}/operation/autotag", headers={**self.h, "Content-Type": "application/json"},
                       json={"assetID": asset["assetID"], "generateReport": False, "shiftHeadings": False}, timeout=60)
        r.raise_for_status()
        poll = r.headers["location"]
        for _ in range(240):
            time.sleep(2)
            s = httpx.get(poll, headers=self.h, timeout=60).json()
            if s.get("status") == "done":
                uri = next(v["downloadUri"] for v in s.values() if isinstance(v, dict) and "downloadUri" in v)
                Path(out).write_bytes(httpx.get(uri, timeout=300).content)
                return
            if s.get("status") == "failed":
                raise RuntimeError(f"Adobe a échoué: {json.dumps(s)[:300]}")
        raise TimeoutError("Adobe n'a pas répondu à temps")


def adobe_units(tagged_pdf):
    """Adobe's tags → the same units as the ground truth (headings, paragraphs, items, tables)."""
    return gold_units(build(tagged_pdf))


def main():
    names = sys.argv[1:] or DEFAULT
    adobe, rows = Adobe(), []
    for name in names:
        folder = Path("bench/data/pdfua_ref") if name.startswith("PDFUA") else Path("bench/data/synth")
        out = Path("out/adobe") / name
        out.mkdir(parents=True, exist_ok=True)
        tagged = out / "adobe_tagged.pdf"
        if not tagged.exists():
            src = folder / f"{name}.pdf"
            if name.startswith("PDFUA"):
                strip_tags(src, out / "untagged.pdf")
                src = out / "untagged.pdf"
            t0 = time.time()
            adobe.autotag(src, tagged)
            print(f"{name}: étiqueté par Adobe en {time.time() - t0:.0f} s")
        gold = gold_units(json.loads((folder / f"{name}.gold.json").read_text()))
        s = score(gold, adobe_units(tagged))
        s["verapdf_compliant"] = bool(verapdf(tagged).get("compliant"))
        rows.append((name, s))
        print(f"  {name[:30]:<30} titres={s['heading_f1_fuzzy']:.2f} niv={s['heading_level_relative']:.2f} "
              f"listes={s['list_item_recall_fuzzy']:.2f} texte={s['text_order']:.2f} PDF/UA={s['verapdf_compliant']}")
    Path("bench/results").mkdir(exist_ok=True)
    Path("bench/results/adobe_autotag.json").write_text(json.dumps(dict(rows), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
