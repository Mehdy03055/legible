# Legible — notes for Claude

Hackathon entry (Nebius × NVIDIA Global AI Hackathon 2026). Deadline 2026-10-30 10:00 PDT (18:00 Paris); submit 2026-10-29.
Project dossier (French): `docs/Legible_dossier_projet.pdf`. The user (Mohamed) writes in French: answer in French, simply.

## What Legible does
Any PDF → accessible outputs (PDF/UA-1 via Typst, accessible HTML, plain-language version, charts as data tables),
verified by veraPDF, with a fix-and-recompile loop. Organisations: whole-site scan via Tavily map/crawl.

## Hard rules
- Hackathon rules: inference on Nebius Token Factory; NVIDIA Nemotron models must do the core work.
- Models (see `legible/llm.py`): Lightning = volume/triage, Super = structure + Typst code, Ultra = whole-document review.
  Reasoning is off by default; turn it on only for hard pages (measure the gain).
- API keys live only in `.env` (written by `scripts/setup_keys.py`). Never print, log or commit them; never ask for them in chat.
- Every quality claim must come from a measurement (Legible-Bench), not from an impression.
- Before building the web UI, tell the user first: they want motion design + Claude design skills, and the app itself
  must meet WCAG 2.1 AA (respect prefers-reduced-motion).
- Licences: project is MIT. Avoid AGPL dependencies (e.g. PyMuPDF); Typst and veraPDF are called as external CLIs.

## Layout
- `legible/` library · `spikes/` day-1 experiments · `scripts/` utilities · `out/` generated files (gitignored)

## Commands
- `.venv/bin/python scripts/setup_keys.py` — store keys
- `.venv/bin/python spikes/spike_nemotron.py` — model capability check (reasoning, tools, JSON, cost)
- `.venv/bin/python spikes/spike_typst_pdfua.py` — Typst PDF/UA-1 + veraPDF check
