"""End to end: PDF in → accessible PDF/UA-1 out, with a report of what was done and what it cost."""
import json
import time
from pathlib import Path

import typst

from .extract import extract
from .render import to_typst
from .structure import structure
from .validate import structure_summary, verapdf


def convert(pdf_path, out_dir, role="super", reasoning="off"):
    pdf_path, out_dir = Path(pdf_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    report = {"source": str(pdf_path), "model": role, "reasoning": reasoning}

    ex = extract(pdf_path)
    (out_dir / "extracted.json").write_text(json.dumps(ex.to_dict(), ensure_ascii=False, indent=1))
    report["extract"] = {"pages": len(ex.pages), "blocks": len(ex.blocks), "tables": len(ex.tables),
                         "images": len(ex.images), "source_tagged": ex.tagged}

    doc, issues, res = structure(ex, role=role, reasoning=reasoning)
    (out_dir / "structure.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    report["structure"] = {"issues_repaired": issues, "prompt_tokens": res.prompt_tokens,
                           "completion_tokens": res.completion_tokens, "cost_usd": round(res.cost, 6),
                           "latency_s": round(res.latency_s, 2)}

    src = to_typst(doc, ex)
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
