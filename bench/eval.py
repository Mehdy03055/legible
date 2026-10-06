"""Legible-Bench scoring: compare the rebuilt structure with the known ground truth.

Usage: .venv/bin/python -m bench.eval [--data bench/data/synth] [--model super] [--reasoning off]
"""
import argparse
import json
import re
import time
import unicodedata
from bisect import bisect_left
from pathlib import Path

from legible.pipeline import convert

STRIP_BULLET = re.compile(r"^(•|▪|◦|‣|●|–|-|\*)\s+")


def norm(text, n=60):
    text = unicodedata.normalize("NFKC", text).lower()
    text = STRIP_BULLET.sub("", text.strip())
    return re.sub(r"\W+", " ", text).strip()[:n]


def gold_units(gold):
    units = []
    for el in gold["elements"]:
        if el["type"] == "heading":
            units.append(("heading", norm(el["text"]), el["level"]))
        elif el["type"] == "paragraph":
            units.append(("paragraph", norm(el["text"]), None))
        elif el["type"] == "list":
            units += [("item", norm(x), None) for x in el["items"]]
        elif el["type"] == "table":
            units.append(("table", norm(" ".join(el["rows"][0])), None))
    return units


def pred_units(structure, extracted):
    blocks = {b["id"]: b["text"] for b in extracted["blocks"]}
    tables = {t["id"]: t for t in extracted["tables"]}
    units = []
    for el in structure["elements"]:
        t = el["type"]
        if t == "heading":
            units.append(("heading", norm(" ".join(blocks[i] for i in el["blocks"])), el["level"]))
        elif t == "paragraph":
            units.append(("paragraph", norm(" ".join(blocks[i] for i in el["blocks"])), None))
        elif t == "list":
            units += [("item", norm(blocks[i]), None) for i in el["items"]]
        elif t == "table":
            units.append(("table", norm(" ".join(tables[el["table"]]["rows"][0])), None))
        elif t == "artifact":
            units += [("artifact", norm(blocks[i]), None) for i in el["blocks"]]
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
    return {"heading_f1": f1, "heading_level_acc": level_acc, "list_item_recall": item_rec,
            "reading_order": order, "content_coverage": coverage, "artifact_leak": artifact_leak}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="bench/data/synth")
    ap.add_argument("--model", default="super")
    ap.add_argument("--reasoning", default="off")
    args = ap.parse_args()
    rows, cost, secs, compiled = [], 0.0, 0.0, 0
    for gpath in sorted(Path(args.data).glob("*.gold.json")):
        name = gpath.name.replace(".gold.json", "")
        out = Path("out/bench") / f"{args.model}-{args.reasoning}" / name
        rep = convert(Path(args.data) / f"{name}.pdf", out, role=args.model, reasoning=args.reasoning)
        gold = json.loads(gpath.read_text())
        pred = pred_units(json.loads((out / "structure.json").read_text()),
                          json.loads((out / "extracted.json").read_text()))
        s = score(gold_units(gold), pred)
        s["pdfua_compiled"] = rep["compile"]["ok"]
        compiled += rep["compile"]["ok"]
        cost += rep["structure"]["cost_usd"]
        secs += rep["total_s"]
        rows.append((name, s))
        print(f"{name:<18} titres F1={s['heading_f1']:.2f} niveaux={s['heading_level_acc']:.2f} "
              f"listes={s['list_item_recall']:.2f} ordre={s['reading_order']:.2f} "
              f"couverture={s['content_coverage']:.2f} fuite_artefacts={s['artifact_leak']} "
              f"PDF/UA={'oui' if s['pdfua_compiled'] else 'NON'}")
    keys = ["heading_f1", "heading_level_acc", "list_item_recall", "reading_order", "content_coverage"]
    avg = {k: round(sum(r[1][k] for r in rows) / len(rows), 3) for k in keys}
    summary = {"model": args.model, "reasoning": args.reasoning, "documents": len(rows), "averages": avg,
               "pdfua_compiled": f"{compiled}/{len(rows)}", "cost_usd": round(cost, 5),
               "seconds": round(secs, 1), "date": time.strftime("%Y-%m-%d %H:%M")}
    print("\nMOYENNES", json.dumps(summary, ensure_ascii=False))
    res = Path("bench/results")
    res.mkdir(parents=True, exist_ok=True)
    (res / f"{Path(args.data).name}-{args.model}-{args.reasoning}.json").write_text(
        json.dumps({"summary": summary, "per_document": dict(rows)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
