"""Blocks → document structure, decided by Nemotron Super and checked by code.

The model only returns block ids, types, levels and order. Text always comes from
the source blocks, so the model cannot alter what the document says.
"""
import json
from dataclasses import replace
import re

from . import llm
from .extract import PAGE_NUMBER_RE

SYSTEM = """You rebuild the logical structure of a PDF so that blind readers can navigate it with a screen reader.
You receive text blocks (id, page, position, font size, bold/italic, text excerpt), detected tables and images.

Return ONE JSON object:
{
 "title": "document title (copied from the main heading block)",
 "lang": "ISO 639-1 code of the main language",
 "elements": [ ...in the order a human reads the document... ]
}
Element types:
 {"type":"heading","level":1-6,"blocks":["<id>", ...]} a heading may wrap onto several consecutive blocks
                                                     (e.g. a title in two sizes): list them all
 {"type":"paragraph","blocks":["<id>", ...]}          consecutive blocks of the same paragraph, in order
 {"type":"list","ordered":false,"items":["<id>", ...]} one block per item
 {"type":"table","table":"<table id>","header_rows":1}
 {"type":"figure","image":"<image id>","caption_block":"<id or null>"}
 {"type":"artifact","blocks":["<id>", ...]}           running headers, footers, page numbers, decoration

Rules:
- Use every block id exactly once. Never invent ids. Do not output text.
- Headings: judged from size, weight and role, not from numbering alone. Body text is never a heading.
  A bold sentence that introduces a list ("... include:") is a paragraph, not a heading.
  A section number in its own block ("3.2") belongs to the heading next to it.
  Levels follow the visual hierarchy: the largest heading is level 1; never skip a level.
- Reading order: items are listed in a probable reading order computed from the layout (columns detected).
  Keep that order unless it is clearly wrong. For multi-column pages, finish a column before the next one.
- Artifacts are only page decoration: page numbers, and running headers/footers repeated on several pages.
  On a single-page document, letterheads, addresses and contact details are content, not artifacts.
"""


def _describe(ex, max_chars=160):
    """One line per block, table and image, listed in page/vertical order so tables appear where they sit."""
    entries = []
    for b in ex.blocks:
        style = f"{b.size}pt{' bold' if b.bold else ''}{' italic' if b.italic else ''}"
        text = b.text if len(b.text) <= max_chars else b.text[:max_chars] + "…"
        role = {"running": " | RUNNING HEADER/FOOTER", "page_number": " | PAGE NUMBER"}.get(b.role, "")
        entries.append((b.page, b.order, b.x0,
                        f'{b.id} | page {b.page} | x={b.x0:.0f}-{b.x1:.0f} y={b.top:.0f} | {style} | "{text}"{role}'))
    for t in ex.tables:
        entries.append((t.page, t.order, t.bbox[0],
                        f"TABLE {t.id} | page {t.page} | x={t.bbox[0]:.0f}-{t.bbox[2]:.0f} y={t.bbox[1]:.0f}-{t.bbox[3]:.0f} | "
                        f"{len(t.rows)} rows x {max(len(r) for r in t.rows)} cols"
                        f"{' | first row looks like a header' if t.header_hint else ''} | first row: {t.rows[0]}"))
    for im in ex.images:
        label = "CHART/DRAWING" if im.kind == "vector" else "IMAGE"
        inner = f' | text inside: "{im.text[:100]}"' if im.text else ""
        entries.append((im.page, im.order, im.bbox[0], f"{label} {im.id} | page {im.page} | bbox={im.bbox}{inner}"))
    entries.sort(key=lambda e: (e[0], e[1], e[2]))
    pages = ", ".join(f"page {i + 1}: {w:.0f}x{h:.0f}" for i, (w, h) in enumerate(ex.pages))
    return f"Page sizes: {pages}\n\n" + "\n".join(e[3] for e in entries)


def _repair(raw, ex, order="model"):
    """Enforce the rules the model may break: known ids, each block once, valid heading levels."""
    blocks = {b.id: b for b in ex.blocks}
    tables = {t.id for t in ex.tables}
    images = {i.id for i in ex.images}
    decoration = {b.id for b in ex.blocks if b.role}
    used, out, issues = set(), [], []

    def take(ids):
        ok = [i for i in ids if i in blocks and i not in used]
        bad = [i for i in ids if i not in blocks or i in used]
        if bad:
            issues.append(f"ids ignorés: {bad}")
        used.update(ok)
        content = [i for i in ok if i not in decoration]
        if len(content) < len(ok):
            out.append({"type": "artifact", "blocks": [i for i in ok if i in decoration]})
        return content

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
            # code decides what is decoration: the model may only confirm flagged blocks or lone page numbers
            ids = take(el.get("blocks", []))
            kept = [i for i in ids if not PAGE_NUMBER_RE.match(blocks[i].text.strip())]
            if len(kept) < len(ids):
                out.append({"type": "artifact", "blocks": [i for i in ids if i not in kept]})
            if kept:
                issues.append(f"contenu marqué décoration par le modèle, gardé comme texte: {kept}")
                out.append({"type": "paragraph", "blocks": kept})

    table_pos = {t.id: (t.page, t.order) for t in ex.tables}
    image_pos = {i.id: (i.page, i.order) for i in ex.images}

    def position(el):
        if el["type"] == "table":
            return table_pos[el["table"]]
        if el["type"] == "figure":
            return image_pos[el["image"]]
        ids = el.get("blocks") or el.get("items") or []
        return min(((blocks[i].page, blocks[i].order) for i in ids), default=None)

    def insert_in_place(new, pos):
        """Put a forgotten element after the last element that comes before it on the page."""
        for k in range(len(out) - 1, -1, -1):
            p = position(out[k])
            if p is not None and p <= pos:
                out.insert(k + 1, new)
                return
        out.insert(0, new)

    missing = [b.id for b in ex.blocks if b.id not in used]
    if missing:
        issues.append(f"blocs oubliés par le modèle, réinsérés à leur place: {missing}")
        for i in missing:
            b = blocks[i]
            insert_in_place({"type": "artifact" if b.role else "paragraph", "blocks": [i]}, (b.page, b.order))
    for t in sorted(tables):
        issues.append(f"tableau oublié, réinséré: {t}")
        insert_in_place({"type": "table", "table": t, "header_rows": 1}, table_pos[t])
    for i in sorted(images):
        insert_in_place({"type": "figure", "image": i, "caption_blocks": []}, image_pos[i])

    out = _lists_from_markers(out, blocks)

    if order == "layout":
        # reading order from the page geometry (XY-cut); the model only decides what each block is
        out.sort(key=lambda el: position(el) or (0, 0))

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


ITEM_RE = re.compile(r"^(•|▪|◦|‣|●|■|□|–|-|\*)\s")
NUM_RE = re.compile(r"^(\d{1,2})[.)]\s")


def _lists_from_markers(out, blocks):
    """Code-level list repair: consecutive single-block elements that start with a bullet form a
    list; consecutive ones numbered 1, 2, 3… (with nothing in between) form an ordered list.
    Numbered section headings separated by their content are left alone."""
    def single(el):
        ids = el.get("blocks") or []
        return blocks[ids[0]].text if el["type"] in ("paragraph", "heading") and len(ids) == 1 else None

    res, i = [], 0
    while i < len(out):
        el = out[i]
        # bullets: paragraphs (or lists) whose blocks start with a bullet
        if el["type"] in ("paragraph", "list") and (el["type"] == "list" or (single(el) and ITEM_RE.match(single(el)))):
            items, j = [], i
            while j < len(out) and (out[j]["type"] == "list" and not out[j].get("ordered")
                                    or (single(out[j]) and out[j]["type"] == "paragraph" and ITEM_RE.match(single(out[j])))):
                items += out[j].get("items") or out[j]["blocks"]
                j += 1
            if j - i >= 2 or el["type"] == "list":
                res.append({"type": "list", "ordered": False, "items": items})
                i = j
                continue
        # numbering 1, 2, 3… on consecutive single blocks
        m = NUM_RE.match(single(el) or "")
        if m:
            j, n = i, int(m.group(1))
            while j < len(out) and (mm := NUM_RE.match(single(out[j]) or "")) and int(mm.group(1)) == n + (j - i):
                j += 1
            if j - i >= 3:
                res.append({"type": "list", "ordered": True, "items": [out[k]["blocks"][0] for k in range(i, j)]})
                i = j
                continue
        res.append(el)
        i += 1
    return res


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


def structure(ex, role="super", reasoning="off", max_blocks=120, order="model"):
    """Long documents are processed a few pages at a time; the headings found so far are passed
    along so heading levels stay consistent across chunks."""
    blocks = {b.id: b for b in ex.blocks}
    elements, title, lang, outline, fallback_notes = [], None, None, [], []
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
        raw = None
        for mode in ([reasoning, "off"] if reasoning != "off" else ["off", "off"]):
            res = llm.chat(role, msgs, reasoning=mode, response_format={"type": "json_object"},
                           max_tokens=24000 if mode != "off" else 12000, temperature=0.0)
            usage.prompt_tokens += res.prompt_tokens
            usage.completion_tokens += res.completion_tokens
            usage.latency_s += res.latency_s
            try:
                raw = json.loads(res.text)
                break
            except json.JSONDecodeError:
                fallback_notes.append(f"pages {pages[0]}-{pages[-1]}: réponse illisible en mode {mode}, nouvel essai")
        if raw is None:
            fallback_notes.append(f"pages {pages[0]}-{pages[-1]}: structure non obtenue, blocs gardés dans l'ordre de la page")
            raw = {"elements": []}
        title = title or raw.get("title")
        lang = lang or raw.get("lang")
        for el in raw.get("elements", []):
            elements.append(el)
            if el.get("type") == "heading":
                bid = el.get("block") or (el.get("blocks") or [None])[0]
                if bid in blocks:
                    outline.append((el.get("level"), blocks[bid].text[:80]))
    doc, issues = _repair({"title": title, "lang": lang, "elements": elements}, ex, order=order)
    return doc, fallback_notes + issues, usage
