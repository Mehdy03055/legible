"""Validation: veraPDF (PDF/UA-1) when installed, plus structural checks we can always run."""
import json
import shutil
import subprocess
from collections import Counter

from pypdf import PdfReader


def verapdf(pdf_path):
    exe = shutil.which("verapdf")
    if not exe:
        return {"available": False}
    r = subprocess.run([exe, "--flavour", "ua1", "--format", "json", str(pdf_path)],
                       capture_output=True, text=True, timeout=300)
    try:
        report = json.loads(r.stdout)
        job = report["report"]["jobs"][0]
        vr = job["validationResult"]
        vr = vr[0] if isinstance(vr, list) else vr
        failed = [{"clause": c["clause"], "test": c["testNumber"], "description": c.get("description", "")}
                  for c in vr["details"].get("ruleSummaries", []) if c.get("ruleStatus") == "FAILED"]
        return {"available": True, "compliant": bool(vr["compliant"]), "failed_rules": failed}
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        return {"available": True, "compliant": None, "error": f"rapport illisible: {e}", "raw": r.stdout[-500:]}


def structure_summary(pdf_path):
    """What a screen reader will find: tag counts, language, title, alt texts."""
    r = PdfReader(str(pdf_path))
    root = r.trailer["/Root"]
    tags, alts = Counter(), []

    def walk(node):
        node = node.get_object()
        if isinstance(node, dict):
            if node.get("/S"):
                tags[str(node["/S"])[1:]] += 1
            if "/Alt" in node:
                alts.append(str(node["/Alt"]))
            kids = node.get("/K")
            for k in (kids if isinstance(kids, list) else [kids] if kids is not None else []):
                try:
                    walk(k)
                except Exception:  # noqa: BLE001 — marked-content ids are ints, skip them
                    pass

    if "/StructTreeRoot" in root:
        walk(root["/StructTreeRoot"])
    return {"tagged": "/StructTreeRoot" in root, "lang": str(root.get("/Lang") or ""),
            "title": (r.metadata or {}).get("/Title"), "tags": dict(tags), "alt_texts": alts}
