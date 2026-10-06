"""Document structure → Typst source → PDF/UA-1.

Rendering is deterministic code: every piece of text is inserted as a Typst string
literal, so nothing in the source document can be interpreted as markup.
"""
import re
from pathlib import Path

BULLET_PREFIX = re.compile(r"^(•|▪|◦|‣|●|–|-|\*)\s+")
NUMBER_PREFIX = re.compile(r"^\d{1,2}[.)]\s+")


def lit(text):
    """Typst string literal inserted in markup: #"..." (only \\ and " need escaping)."""
    text = " ".join(str(text).split())
    return '#"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_typst(doc, ex, images_dir=None):
    blocks = {b.id: b for b in ex.blocks}
    tables = {t.id: t for t in ex.tables}

    def text_of(ids):
        return " ".join(blocks[i].text for i in ids)

    out = [f"#set document(title: {lit(doc['title'])[1:]})",
           f'#set text(lang: "{doc["lang"]}")',
           "#set page(paper: \"a4\", margin: 2.2cm)",
           "#set par(justify: false)",
           ""]
    for el in doc["elements"]:
        t = el["type"]
        if t == "heading":
            out.append(f"#heading(level: {el['level']})[{lit(text_of(el['blocks']))}]")
        elif t == "paragraph":
            out.append(lit(text_of(el["blocks"])))
        elif t == "list":
            fn = "enum" if el.get("ordered") else "list"
            prefix = NUMBER_PREFIX if el.get("ordered") else BULLET_PREFIX
            items = ", ".join(f"[{lit(prefix.sub('', blocks[i].text))}]" for i in el["items"])
            out.append(f"#{fn}({items})")
        elif t == "table":
            tb = tables[el["table"]]
            ncol = max(len(r) for r in tb.rows)
            rows = [r + [""] * (ncol - len(r)) for r in tb.rows]
            h = max(0, min(el.get("header_rows", 1), len(rows) - 1))
            cells = []
            if h:
                cells.append("table.header(" + ", ".join(f"[{lit(c)}]" for row in rows[:h] for c in row) + ")")
            cells += [f"[{lit(c)}]" for row in rows[h:] for c in row]
            out.append(f"#table(columns: {ncol}, " + ", ".join(cells) + ")")
        elif t == "figure":
            alt = el.get("alt")
            path = Path(images_dir) / f"{el['image']}.png" if images_dir else None
            if alt and path and path.exists():
                cap = text_of(el.get("caption_blocks", []))
                caption = f", caption: [{lit(cap)}]" if cap else ""
                out.append(f"#figure(image({lit('img/' + path.name)[1:]}, alt: {lit(alt)[1:]}){caption})")
                rows = el.get("data_table") or []
                rows = [[str(c) for c in r] for r in rows if isinstance(r, list) and r]
                if len(rows) >= 2:
                    ncol = max(len(r) for r in rows)
                    rows = [r + [""] * (ncol - len(r)) for r in rows]
                    cells = ["table.header(" + ", ".join(f"[{lit(c)}]" for c in rows[0]) + ")"]
                    cells += [f"[{lit(c)}]" for r in rows[1:] for c in r]
                    out.append(f"#table(columns: {ncol}, " + ", ".join(cells) + ")")
        # artifacts (running headers, page numbers) are dropped from the accessible version
        out.append("")
    return "\n".join(out)
