"""Synthetic Legible-Bench documents: untagged PDFs whose true structure we know.

Each document is generated from a structure (the ground truth) and rendered with
reportlab, which produces a visually normal but untagged PDF — exactly what a
screen reader cannot use. The pipeline must recover the structure.

Usage: .venv/bin/python -m bench.synth --n 5 --out bench/data/synth
"""
import argparse
import json
import random
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle,
                                ListFlowable, ListItem, FrameBreak)

ORGS = ["Mairie de Valbonne-sur-Loire", "Communauté de communes du Val d'Arly", "Ville de Saint-Aubin",
        "Centre communal d'action sociale de Montreuil-Bellay", "Département de la Haute-Vienne"]
TOPICS = [
    ("Demande d'aide au logement", ["Conditions d'attribution", "Pièces à fournir", "Montant de l'aide", "Dépôt du dossier"]),
    ("Inscription à la restauration scolaire", ["Qui peut s'inscrire", "Tarifs", "Documents nécessaires", "Calendrier"]),
    ("Aide aux transports pour les seniors", ["Bénéficiaires", "Plafonds de ressources", "Démarches", "Contacts"]),
    ("Ordre du jour du conseil municipal", ["Finances", "Urbanisme", "Vie associative", "Questions diverses"]),
    ("Guide de la collecte des déchets", ["Jours de collecte", "Tri sélectif", "Encombrants", "Déchetterie"]),
]
SENTENCES = [
    "Cette aide est destinée aux foyers dont les ressources ne dépassent pas les plafonds indiqués ci-dessous.",
    "Le dossier doit être déposé complet au plus tard un mois avant la date souhaitée.",
    "Tout dossier incomplet sera retourné au demandeur sans être instruit.",
    "Les services municipaux restent à votre disposition pour vous accompagner dans vos démarches.",
    "Le montant est calculé en fonction de la composition du foyer et des revenus de l'année précédente.",
    "Une réponse vous sera adressée par courrier dans un délai de trois semaines.",
    "Les informations recueillies font l'objet d'un traitement destiné à l'instruction de votre demande.",
    "En cas de changement de situation, vous devez en informer le service dans les meilleurs délais.",
    "La commission se réunit chaque premier mardi du mois en salle du conseil.",
    "Les justificatifs doivent dater de moins de trois mois à la date du dépôt.",
]
LIST_ITEMS = ["Une pièce d'identité en cours de validité", "Le dernier avis d'imposition",
              "Un justificatif de domicile de moins de trois mois", "Un relevé d'identité bancaire",
              "L'attestation de la caisse d'allocations familiales", "Le formulaire signé et daté"]


def make_structure(rng):
    org = rng.choice(ORGS)
    title, sections = rng.choice(TOPICS)
    els = [{"type": "heading", "level": 1, "text": title},
           {"type": "paragraph", "text": " ".join(rng.sample(SENTENCES, 2))}]
    for i, sec in enumerate(sections):
        els.append({"type": "heading", "level": 2, "text": f"{i + 1}. {sec}"})
        els.append({"type": "paragraph", "text": " ".join(rng.sample(SENTENCES, rng.randint(1, 3)))})
        kind = rng.choice(["list", "table", "sub", "none"])
        if kind == "list":
            els.append({"type": "list", "ordered": False, "items": rng.sample(LIST_ITEMS, rng.randint(3, 5))})
        elif kind == "table":
            rows = [["Composition du foyer", "Plafond mensuel", "Aide maximale"]]
            for n in range(1, rng.randint(3, 5)):
                rows.append([f"{n} personne{'s' if n > 1 else ''}", f"{900 + 350 * n} €", f"{60 + 25 * n} €"])
            els.append({"type": "table", "header_rows": 1, "rows": rows})
        elif kind == "sub":
            els.append({"type": "heading", "level": 3, "text": rng.choice(["Cas particuliers", "À savoir", "Exemple"])})
            els.append({"type": "paragraph", "text": " ".join(rng.sample(SENTENCES, 2))})
    return {"org": org, "title": title, "lang": "fr", "elements": els}


def render(structure, path, two_columns=False):
    styles = {
        1: ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=19, leading=23, spaceAfter=10),
        2: ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13.5, leading=17, spaceBefore=10, spaceAfter=5),
        3: ParagraphStyle("h3", fontName="Helvetica-BoldOblique", fontSize=11, leading=14, spaceBefore=6, spaceAfter=3),
    }
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=13.5, spaceAfter=6)
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=9, leading=11)
    cellh = ParagraphStyle("cellh", fontName="Helvetica-Bold", fontSize=9, leading=11)

    flow = []
    for el in structure["elements"]:
        t = el["type"]
        if t == "heading":
            flow.append(Paragraph(el["text"], styles[el["level"]]))
        elif t == "paragraph":
            flow.append(Paragraph(el["text"], body))
        elif t == "list":
            flow.append(ListFlowable([ListItem(Paragraph(x, body)) for x in el["items"]], bulletType="bullet",
                                     start="•", leftIndent=14))
        elif t == "table":
            data = [[Paragraph(c, cellh if r < el["header_rows"] else cell) for c in row]
                    for r, row in enumerate(el["rows"])]
            tb = Table(data, hAlign="LEFT")
            tb.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E5E7EB"))]))
            flow += [tb, Spacer(1, 8)]

    org = structure["org"]

    def deco(c, doc):
        c.saveState()
        c.setFont("Helvetica", 8)
        c.drawString(56, A4[1] - 36, org)
        c.drawRightString(A4[0] - 56, 30, f"Page {doc.page}")
        c.restoreState()

    doc = BaseDocTemplate(str(path), pagesize=A4, leftMargin=56, rightMargin=56, topMargin=60, bottomMargin=50)
    if two_columns:
        w = (doc.width - 18) / 2
        frames = [Frame(doc.leftMargin, doc.bottomMargin, w, doc.height, id="c1"),
                  Frame(doc.leftMargin + w + 18, doc.bottomMargin, w, doc.height, id="c2")]
    else:
        frames = [Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="c1")]
    doc.addPageTemplates([PageTemplate("p", frames, onPage=deco)])
    doc.build(flow)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="bench/data/synth")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    for i in range(args.n):
        s = make_structure(rng)
        two = i % 3 == 2
        name = f"synth_{i:03d}{'_2col' if two else ''}"
        render(s, out / f"{name}.pdf", two_columns=two)
        s["layout"] = "two_columns" if two else "single"
        (out / f"{name}.gold.json").write_text(json.dumps(s, ensure_ascii=False, indent=1))
        print("écrit", name)


if __name__ == "__main__":
    main()
