"""End to end: PDF in → accessible PDF/UA-1 out, with a report of what was done and what it cost."""
import json
import time
from pathlib import Path

import typst

from concurrent.futures import ThreadPoolExecutor

from .extract import extract
from .figures import alt_text, describe, render_region
from .render import to_typst
from .structure import structure
from .validate import structure_summary, verapdf


def _figures(doc, ex, pdf_path, out_dir, min_area=0.002):
    """Describe each figure (vision model) and write its alt text (Nemotron), in parallel.
    Tiny images (under 0.2 % of the page) are treated as decoration without a model call."""
    blocks = {b.id: b for b in ex.blocks}
    images = {i.id: i for i in ex.images}
    (out_dir / "img").mkdir(exist_ok=True)
    els = doc["elements"]

    def context(k):
        texts = []
        for el in els[max(0, k - 2):k + 2]:
            texts += [blocks[i].text for i in (el.get("blocks") or el.get("items") or []) if i in blocks]
        return " ".join(texts)

    def work(k):
        el = els[k]
        im = images[el["image"]]
        w, h = ex.pages[im.page - 1]
        area = (im.bbox[2] - im.bbox[0]) * (im.bbox[3] - im.bbox[1]) / (w * h)
        if area < min_area:
            return k, {"decorative": True, "alt": "", "data_table": None}, 0.0
        img = render_region(pdf_path, im.page, im.bbox)
        img.save(out_dir / "img" / f"{im.id}.png")
        seen = describe(img)
        if seen.text.strip().upper().startswith("DECORATIVE"):
            return k, {"decorative": True, "alt": "", "data_table": None}, seen.cost
        caption = " ".join(blocks[i].text for i in el.get("caption_blocks", []) if i in blocks)
        data, res = alt_text(seen.text, im.text, caption, context(k), doc["lang"])
        return k, data, seen.cost + res.cost

    targets = [k for k, el in enumerate(els) if el["type"] == "figure"]
    cost, decorative = 0.0, 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        for k, data, c in pool.map(lambda k: _safe(work, k), targets):
            cost += c
            if data.get("decorative") or not data.get("alt"):
                els[k]["type"] = "artifact_figure"
                decorative += 1
            else:
                els[k]["alt"] = data["alt"]
                els[k]["data_table"] = data.get("data_table")
    return {"figures": len(targets), "decorative": decorative, "described": len(targets) - decorative,
            "cost_usd": round(cost, 6)}


def _safe(fn, k):
    try:
        return fn(k)
    except Exception as e:  # noqa: BLE001 — a figure that fails is flagged, the document still converts
        return k, {"decorative": False, "alt": "", "error": str(e)[:200]}, 0.0


def convert(pdf_path, out_dir, role="super", reasoning="off", figures=True, order="model"):
    pdf_path, out_dir = Path(pdf_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    report = {"source": str(pdf_path), "model": role, "reasoning": reasoning, "order": order}

    ex = extract(pdf_path)
    (out_dir / "extracted.json").write_text(json.dumps(ex.to_dict(), ensure_ascii=False, indent=1))
    report["extract"] = {"pages": len(ex.pages), "blocks": len(ex.blocks), "tables": len(ex.tables),
                         "images": len(ex.images), "source_tagged": ex.tagged}

    doc, issues, res = structure(ex, role=role, reasoning=reasoning, order=order)
    (out_dir / "structure.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    report["structure"] = {"issues_repaired": issues, "prompt_tokens": res.prompt_tokens,
                           "completion_tokens": res.completion_tokens, "cost_usd": round(res.cost, 6),
                           "latency_s": round(res.latency_s, 2)}

    report["figures"] = _figures(doc, ex, pdf_path, out_dir) if figures else {"skipped": True}
    (out_dir / "structure.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1))

    src = to_typst(doc, ex, images_dir=out_dir / "img")
    typ = out_dir / "accessible.typ"
    typ.write_text(src)
    pdf_out = out_dir / "accessible.pdf"
    try:
        typst.compile(str(typ), output=str(pdf_out), pdf_standards="ua-1")
        report["compile"] = {"ok": True}
    except Exception as e:  # noqa: BLE001
        report["compile"] = {"ok": False, "error": str(e)[:2000]}

    if report["compile"]["ok"]:
        report["output"] = structure_summary(pdf_out)
        report["verapdf"] = verapdf(pdf_out)
    report["total_s"] = round(time.time() - t0, 2)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    return report
