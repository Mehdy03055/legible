"""Blocks → document structure, decided by Nemotron Super and checked by code.

The model only returns block ids, types, levels and order. Text always comes from
the source blocks, so the model cannot alter what the document says.
"""
import json
from dataclasses import replace
import re

from . import llm

SYSTEM = """You rebuild the logical structure of a PDF so that blind readers can navigate it with a screen reader.
You receive text blocks (id, page, position, font size, bold/italic, text excerpt), detected tables and images.

Return ONE JSON object:
{
 "title": "document title (copied from the main heading block)",
 "lang": "ISO 639-1 code of the main language",
 "elements": [ ...in the order a human reads the document... ]
}
Element types:
 {"type":"heading","level":1-6,"block":"<id>"}
 {"type":"paragraph","blocks":["<id>", ...]}          consecutive blocks of the same paragraph, in order
 {"type":"list","ordered":false,"items":["<id>", ...]} one block per item
 {"type":"table","table":"<table id>","header_rows":1}
 {"type":"figure","image":"<image id>","caption_block":"<id or null>"}
 {"type":"artifact","blocks":["<id>", ...]}           running headers, footers, page numbers, decoration

Rules:
- Use every block id exactly once. Never invent ids. Do not output text.
- Headings: judged from size, weight and role, not from numbering alone. Body text is never a heading.
  Levels follow the visual hierarchy: the largest heading is level 1; never skip a level.
- Reading order: for multi-column pages, finish the left column before the right one.
- Repeated small text at the very top/bottom of pages (organisation name, "Page n") is an artifact.
"""


def _describe(ex, max_chars=160):
    """One line per block, table and image, listed in page/vertical order so tables appear where they sit."""
    entries = []
    for b in ex.blocks:
        style = f"{b.size}pt{' bold' if b.bold else ''}{' italic' if b.italic else ''}"
        text = b.text if len(b.text) <= max_chars else b.text[:max_chars] + "…"
        entries.append((b.page, b.top, b.x0,
                        f'{b.id} | page {b.page} | x={b.x0:.0f}-{b.x1:.0f} y={b.top:.0f} | {style} | "{text}"'))
    for t in ex.tables:
        entries.append((t.page, t.bbox[1], t.bbox[0],
                        f"TABLE {t.id} | page {t.page} | x={t.bbox[0]:.0f}-{t.bbox[2]:.0f} y={t.bbox[1]:.0f}-{t.bbox[3]:.0f} | "
                        f"{len(t.rows)} rows x {max(len(r) for r in t.rows)} cols | first row: {t.rows[0]}"))
    for im in ex.images:
        entries.append((im.page, im.bbox[1], im.bbox[0], f"IMAGE {im.id} | page {im.page} | bbox={im.bbox}"))
    entries.sort(key=lambda e: (e[0], e[1], e[2]))
    pages = ", ".join(f"page {i + 1}: {w:.0f}x{h:.0f}" for i, (w, h) in enumerate(ex.pages))
    return f"Page sizes: {pages}\n\n" + "\n".join(e[3] for e in entries)


def _repair(raw, ex):
    """Enforce the rules the model may break: known ids, each block once, valid heading levels."""
    blocks = {b.id: b for b in ex.blocks}
    tables = {t.id for t in ex.tables}
    images = {i.id for i in ex.images}
    used, out, issues = set(), [], []

    def take(ids):
        ok = [i for i in ids if i in blocks and i not in used]
        bad = [i for i in ids if i not in blocks or i in used]
        if bad:
            issues.append(f"ids ignorés: {bad}")
        used.update(ok)
        return ok

    for el in raw.get("elements", []):
        t = el.get("type")
        if t == "heading":
            ids = take([el.get("block")] if el.get("block") else el.get("blocks", []))
            if ids:
                out.append({"type": "heading", "level": int(el.get("level", 2)), "blocks": ids})
        elif t == "paragraph":
            ids = take(el.get("blocks", []))
            if ids:
                out.append({"type": "paragraph", "blocks": ids})
        elif t == "list":
            ids = take(el.get("items", []))
            if ids:
                out.append({"type": "list", "ordered": bool(el.get("ordered")), "items": ids})
        elif t == "table" and el.get("table") in tables:
            out.append({"type": "table", "table": el["table"], "header_rows": int(el.get("header_rows", 1))})
            tables.discard(el["table"])
        elif t == "figure" and el.get("image") in images:
            cap = take([el["caption_block"]]) if el.get("caption_block") else []
            out.append({"type": "figure", "image": el["image"], "caption_blocks": cap})
            images.discard(el["image"])
        elif t == "artifact":
            ids = take(el.get("blocks", []))
            if ids:
                out.append({"type": "artifact", "blocks": ids})

    missing = [b.id for b in ex.blocks if b.id not in used]
    if missing:
        issues.append(f"blocs oubliés par le modèle, ajoutés comme paragraphes: {missing}")
        for i in missing:
            out.append({"type": "paragraph", "blocks": [i]})
    for t in sorted(tables):
        issues.append(f"tableau oublié, ajouté: {t}")
        out.append({"type": "table", "table": t, "header_rows": 1})

    # heading hierarchy: start at 1, never jump more than one level down
    prev = 0
    for el in out:
        if el["type"] == "heading":
            lvl = max(1, min(6, el["level"]))
            if lvl > prev + 1:
                issues.append(f"niveau de titre corrigé {lvl}→{prev + 1}")
                lvl = prev + 1
            el["level"] = prev = lvl

    title = (raw.get("title") or "").strip()
    if not title:
        first = next((e for e in out if e["type"] == "heading"), None)
        title = blocks[first["blocks"][0]].text if first else ex.source
    lang = (raw.get("lang") or "fr").strip().lower()[:2]
    if not re.fullmatch(r"[a-z]{2}", lang):
        lang = "fr"
    return {"title": title, "lang": lang, "elements": out}, issues


def _chunks(ex, max_blocks):
    """Group whole pages so each request stays small; a page is never split."""
    groups, current, count = [], [], 0
    for pno in range(1, len(ex.pages) + 1):
        n = sum(1 for b in ex.blocks if b.page == pno)
        if current and count + n > max_blocks:
            groups.append(current)
            current, count = [], 0
        current.append(pno)
        count += n
    if current:
        groups.append(current)
    return groups


def structure(ex, role="super", reasoning="off", max_blocks=120):
    """Long documents are processed a few pages at a time; the headings found so far are passed
    along so heading levels stay consistent across chunks."""
    blocks = {b.id: b for b in ex.blocks}
    elements, title, lang, outline = [], None, None, []
    usage = llm.Result(model=llm.MODELS.get(role, role), text="")
    for pages in _chunks(ex, max_blocks):
        sub = replace(ex, blocks=[b for b in ex.blocks if b.page in pages],
                      tables=[t for t in ex.tables if t.page in pages],
                      images=[i for i in ex.images if i.page in pages])
        context = ""
        if outline:
            context = ("Headings already found earlier in this document (keep levels consistent):\n"
                       + "\n".join(f"  level {lvl}: {txt}" for lvl, txt in outline[-12:]) + "\n\n")
        msgs = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": context + f"Pages {pages[0]}-{pages[-1]} of {len(ex.pages)}.\n"
                                            + _describe(sub)}]
        res = llm.chat(role, msgs, reasoning=reasoning, response_format={"type": "json_object"},
                       max_tokens=12000, temperature=0.0)
        usage.prompt_tokens += res.prompt_tokens
        usage.completion_tokens += res.completion_tokens
        usage.latency_s += res.latency_s
        raw = json.loads(res.text)
        title = title or raw.get("title")
        lang = lang or raw.get("lang")
        for el in raw.get("elements", []):
            elements.append(el)
            if el.get("type") == "heading":
                bid = el.get("block") or (el.get("blocks") or [None])[0]
                if bid in blocks:
                    outline.append((el.get("level"), blocks[bid].text[:80]))
    doc, issues = _repair({"title": title, "lang": lang, "elements": elements}, ex)
    return doc, issues, usage
