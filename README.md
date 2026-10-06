# Legible

**Make every document readable by everyone.**

In April 2026 the U.S. Department of Justice delayed its web-accessibility deadlines for state and local governments,
citing among other reasons the limits of generative AI for remediation. About 95% of public-facing PDFs are still
inaccessible to blind and low-vision readers, and manual remediation costs roughly $5–8 per page.

Legible is an agent that rebuilds any PDF into accessible formats and checks its own work:

1. **Read** the PDF: text, fonts, positions, images.
2. **Understand** its structure with NVIDIA Nemotron on Nebius Token Factory: headings, reading order, tables, lists, alt text.
3. **Write** the document as Typst source and compile it to **PDF/UA-1**.
4. **Verify** with veraPDF; on failure, the agent fixes the source and recompiles.
5. **Review** the whole document with Nemotron Ultra (up to 1M tokens of context).

Outputs: tagged PDF/UA, accessible HTML, a plain-language version, and charts turned into data tables.
For organisations, Tavily maps a whole website to find and fix every PDF.

> Status: early development for the Nebius × NVIDIA Global AI Hackathon 2026. Numbers will be published from
> measurements (Legible-Bench), not estimates.

## Getting started

Requirements: Python 3.11+, [Typst](https://typst.app) ≥ 0.14, [veraPDF](https://verapdf.org).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/setup_keys.py      # stores keys in .env (never echoed)
.venv/bin/python spikes/spike_typst_pdfua.py
.venv/bin/python spikes/spike_nemotron.py
```

## Built with
- NVIDIA Nemotron 3.5 Lightning, Nemotron 3 Super, Nemotron 3 Ultra — via Nebius Token Factory
- Tavily (Map, Crawl, Extract)
- Typst (PDF/UA-1 export) · veraPDF (validation)

## License
MIT — see [LICENSE](LICENSE).
