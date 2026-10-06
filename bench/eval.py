"""Legible-Bench scoring: compare the rebuilt structure with the known ground truth.

Usage: .venv/bin/python -m bench.eval [--data bench/data/synth] [--model super] [--reasoning off]
"""
import argparse
import difflib
import json
import re
import time
import unicodedata
from bisect import bisect_left
from pathlib import Path

from legible.pipeline import convert

STRIP_BULLET = re.compile(r"^(•|▪|◦|‣|●|■|–|-|\*|\d{1,2}[.)])\s+")


def norm(text, n=60):
    text = unicodedata.normalize("NFKC", text).lower()
    text = STRIP_BULLET.sub("", text.strip())
    return re.sub(r"\W+", " ", text).strip()[:n]


def full(text):
    """Whole text, normalised, for word-sequence comparison (no truncation)."""
    return norm(text, n=10 ** 9)


def gold_units(gold):
    units = []
    for el in gold["elements"]:
        if el["type"] == "heading":
            units.append(("heading", norm(el["text"]), el["level"], full(el["text"])))
        elif el["type"] == "paragraph":
            units.append(("paragraph", norm(el["text"]), None, full(el["text"])))
        elif el["type"] == "list":
            units += [("item", norm(x), None, full(x)) for x in el["items"]]
        elif el["type"] == "table":
            units.append(("table", norm(" ".join(el["rows"][0])), None,
                          full(" ".join(" ".join(map(str, r)) for r in el["rows"]))))
    return units


def pred_units(structure, extracted):
    blocks = {b["id"]: b["text"] for b in extracted["blocks"]}
    tables = {t["id"]: t for t in extracted["tables"]}
    units = []
    for el in structure["elements"]:
        t = el["type"]
        if t == "heading":
            tx = " ".join(blocks[i] for i in el["blocks"])
            units.append(("heading", norm(tx), el["level"], full(tx)))
        elif t == "paragraph":
            tx = " ".join(blocks[i] for i in el["blocks"])
            units.append(("paragraph", norm(tx), None, full(tx)))
        elif t == "list":
            units += [("item", norm(blocks[i]), None, full(blocks[i])) for i in el["items"]]
        elif t == "table":
            rows = tables[el["table"]]["rows"]
            units.append(("table", norm(" ".join(rows[0])), None, full(" ".join(" ".join(r) for r in rows))))
        elif t == "artifact":
            units += [("artifact", norm(blocks[i]), None, full(blocks[i])) for i in el["blocks"]]
    return units


def lis_len(seq):
    tails = []
    for x in seq:
        i = bisect_left(tails, x)
        tails[i:i + 1] = [x]
    return len(tails)


def score(gold, pred):
    g_head = {(u[1]): u[2] for u in gold if u[0] == "heading"}
    p_head = {(u[1]): u[2] for u in pred if u[0] == "heading"}
    tp = set(g_head) & set(p_head)
    prec = len(tp) / len(p_head) if p_head else 0.0
    rec = len(tp) / len(g_head) if g_head else 1.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    level_acc = sum(g_head[k] == p_head[k] for k in tp) / len(tp) if tp else 0.0

    g_items = {u[1] for u in gold if u[0] == "item"}
    p_items = {u[1] for u in pred if u[0] == "item"}
    item_rec = len(g_items & p_items) / len(g_items) if g_items else 1.0

    # reading order over content units found on both sides (by kind + text)
    # texts can repeat (same item in two lists): match the n-th occurrence to the n-th occurrence
    g_keys = [(u[0], u[1]) for u in gold]
    p_keys = [(u[0], u[1]) for u in pred if u[0] != "artifact"]
    slots = {}
    for i, k in enumerate(g_keys):
        slots.setdefault(k, []).append(i)
    seq = []
    for k in p_keys:
        if slots.get(k):
            seq.append(slots[k].pop(0))
    order = lis_len(seq) / len(seq) if seq else 0.0
    coverage = len(seq) / len(g_keys) if g_keys else 1.0

    content_texts = " ".join(u[1] for u in pred if u[0] != "artifact")
    artifact_leak = bool(re.search(r"\bpage \d+\b", content_texts))
    out = {"heading_f1": f1, "heading_level_acc": level_acc, "list_item_recall": item_rec,
           "reading_order": order, "content_coverage": coverage, "artifact_leak": artifact_leak}
    out.update(fair_scores(gold, pred))
    return out


def _fuzzy_match(gold_texts, pred_texts, threshold=0.85):
    """Greedy one-to-one matching by text similarity; returns matched (gold_i, pred_j) pairs."""
    pairs, used = [], set()
    for i, g in enumerate(gold_texts):
        best, best_j = threshold, None
        for j, p in enumerate(pred_texts):
            if j in used:
                continue
            r = difflib.SequenceMatcher(None, g, p).ratio()
            if r >= best:
                best, best_j = r, j
        if best_j is not None:
            used.add(best_j)
            pairs.append((i, best_j))
    return pairs


def fair_scores(gold, pred):
    """Segmentation-tolerant scores, reported next to the strict ones.
    - text_order: similarity of the full word sequence a screen reader would read (gold vs ours)
    - heading_f1_fuzzy / list_item_recall_fuzzy: text matched at >= 85 % similarity
    - heading_level_relative: level accuracy after the best constant shift (e.g. title promoted to H1)"""
    words = lambda units: " ".join(u[3] for u in units if u[0] not in ("artifact",)).split()  # noqa: E731
    gw, pw = words(gold), words(pred)
    text_order = difflib.SequenceMatcher(None, gw, pw, autojunk=False).ratio() if gw and pw else 0.0

    gh = [(u[1], u[2]) for u in gold if u[0] == "heading"]
    ph = [(u[1], u[2]) for u in pred if u[0] == "heading"]
    pairs = _fuzzy_match([g[0] for g in gh], [p[0] for p in ph])
    prec = len(pairs) / len(ph) if ph else 0.0
    rec = len(pairs) / len(gh) if gh else 1.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    best = 0.0
    for shift in range(-2, 3):
        if pairs:
            best = max(best, sum(ph[j][1] - shift == gh[i][1] for i, j in pairs) / len(pairs))

    gi = [u[1] for u in gold if u[0] == "item"]
    pi = [u[1] for u in pred if u[0] == "item"]
    item_rec = len(_fuzzy_match(gi, pi)) / len(gi) if gi else 1.0
    return {"text_order": text_order, "heading_f1_fuzzy": f1, "heading_level_relative": best,
            "list_item_recall_fuzzy": item_rec}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="bench/data/synth")
    ap.add_argument("--model", default="super")
    ap.add_argument("--reasoning", default="off")
    ap.add_argument("--order", default="model", choices=["model", "layout"])
    args = ap.parse_args()
    rows, cost, secs, compiled = [], 0.0, 0.0, 0
    for gpath in sorted(Path(args.data).glob("*.gold.json")):
        name = gpath.name.replace(".gold.json", "")
        out = Path("out/bench") / f"{args.model}-{args.reasoning}-{args.order}" / name
        try:
            rep = convert(Path(args.data) / f"{name}.pdf", out, role=args.model, reasoning=args.reasoning, figures=False, order=args.order)
        except Exception as e:  # noqa: BLE001 — one failing document must not stop the benchmark
            print(f"{name[:30]:<30} ÉCHEC : {type(e).__name__}: {str(e)[:120]}")
            continue
        gold = json.loads(gpath.read_text())
        pred = pred_units(json.loads((out / "structure.json").read_text()),
                          json.loads((out / "extracted.json").read_text()))
        s = score(gold_units(gold), pred)
        s["pdfua_compiled"] = rep["compile"]["ok"]
        s["verapdf_compliant"] = bool(rep.get("verapdf", {}).get("compliant"))
        compiled += rep["compile"]["ok"]
        cost += rep["structure"]["cost_usd"]
        secs += rep["total_s"]
        rows.append((name, s))
        print(f"{name[:30]:<30} strict: titres={s['heading_f1']:.2f} niv={s['heading_level_acc']:.2f} "
              f"listes={s['list_item_recall']:.2f} couv={s['content_coverage']:.2f} | "
              f"juste: texte={s['text_order']:.2f} titres={s['heading_f1_fuzzy']:.2f} "
              f"niv={s['heading_level_relative']:.2f} listes={s['list_item_recall_fuzzy']:.2f} | "
              f"PDF/UA={'oui' if s['pdfua_compiled'] else 'NON'}")
    keys = ["heading_f1", "heading_level_acc", "list_item_recall", "reading_order", "content_coverage",
            "text_order", "heading_f1_fuzzy", "heading_level_relative", "list_item_recall_fuzzy"]
    avg = {k: round(sum(r[1][k] for r in rows) / len(rows), 3) for k in keys}
    vera = sum(1 for r in rows if r[1].get("verapdf_compliant"))
    summary = {"verapdf_compliant": f"{vera}/{len(rows)}", "model": args.model, "reasoning": args.reasoning, "order": args.order, "documents": len(rows), "averages": avg,
               "pdfua_compiled": f"{compiled}/{len(rows)}", "cost_usd": round(cost, 5),
               "seconds": round(secs, 1), "date": time.strftime("%Y-%m-%d %H:%M")}
    print("\nMOYENNES", json.dumps(summary, ensure_ascii=False))
    res = Path("bench/results")
    res.mkdir(parents=True, exist_ok=True)
    (res / f"{Path(args.data).name}-{args.model}-{args.reasoning}-{args.order}.json").write_text(
        json.dumps({"summary": summary, "per_document": dict(rows)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
