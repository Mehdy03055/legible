"""Day-1 spike: can Typst produce a PDF/UA-1 file that veraPDF accepts?

Builds a small document with everything Legible must handle (title, language,
heading hierarchy, list, table with header row, image with alt text, link),
compiles it with `--pdf-standard ua-1`, then validates it with veraPDF.
Also checks that Typst refuses an image without alt text.

Usage: .venv/bin/python spikes/spike_typst_pdfua.py
"""
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "out" / "spike"

GOOD = """#set document(title: "Demande d'aide au logement", author: "Mairie de Démo")
#set text(lang: "fr")

= Demande d'aide au logement

Ce formulaire permet de demander une aide pour payer votre loyer.

== Pièces à fournir

- Une pièce d'identité
- Le dernier avis d'imposition
- Une quittance de loyer

== Plafonds de ressources

#table(
  columns: 3,
  table.header([*Foyer*], [*Zone 1*], [*Zone 2*]),
  [1 personne], [1 200 €], [1 100 €],
  [2 personnes], [1 800 €], [1 650 €],
)

#figure(
  image("chart.png", alt: "Graphique en barres : les demandes passent de 120 en 2024 à 180 en 2025."),
  caption: [Évolution du nombre de demandes],
)

Plus d'informations sur #link("https://www.service-public.fr")[service-public.fr].
"""

BAD = GOOD.replace(', alt: "Graphique en barres : les demandes passent de 120 en 2024 à 180 en 2025."', "")


def make_chart(path):
    img = Image.new("RGB", (400, 240), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([80, 120, 160, 220], fill="#4F46E5")
    d.rectangle([240, 60, 320, 220], fill="#0E9F6E")
    d.line([40, 220, 380, 220], fill="black", width=2)
    img.save(path)


def compile_typ(name, src):
    """Compile with the typst CLI if installed, else with the typst Python package."""
    typ = OUT / f"{name}.typ"
    pdf = OUT / f"{name}.pdf"
    typ.write_text(src)
    if shutil.which("typst"):
        r = subprocess.run(["typst", "compile", "--pdf-standard", "ua-1", str(typ), str(pdf)],
                           capture_output=True, text=True)
        return pdf, r
    import typst
    try:
        typst.compile(str(typ), output=str(pdf), pdf_standards="ua-1")
        return pdf, subprocess.CompletedProcess([], 0, "", "")
    except Exception as e:  # noqa: BLE001
        return pdf, subprocess.CompletedProcess([], 1, "", str(e))


def verapdf(pdf):
    exe = shutil.which("verapdf")
    if not exe:
        return None, "veraPDF absent"
    r = subprocess.run([exe, "--flavour", "ua1", "--format", "text", str(pdf)], capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    return ("PASS" in out and "FAIL" not in out), out[-600:]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    make_chart(OUT / "chart.png")

    pdf, r = compile_typ("good", GOOD)
    print("1) Compilation du document complet :", "OK" if r.returncode == 0 else "ÉCHEC")
    if r.returncode != 0:
        print(r.stderr[-1500:])
        return
    ok, report = verapdf(pdf)
    print("   veraPDF PDF/UA-1 :", {True: "CONFORME", False: "NON CONFORME", None: "non testé"}[ok])
    print("   " + report.replace("\n", "\n   "))

    _, r = compile_typ("bad", BAD)
    refused = r.returncode != 0
    print("2) Image sans texte alternatif :", "refusée par Typst (attendu)" if refused else "ACCEPTÉE (inattendu)")
    if refused:
        print("   " + r.stderr.strip().splitlines()[0][:160])


if __name__ == "__main__":
    main()
