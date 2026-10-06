# Day-1 spikes — 2026-10-06

## Nemotron on Token Factory (`spikes/spike_nemotron.py`)

Reasoning is controlled with `chat_template_kwargs.enable_thinking`; the reasoning text comes back in
`reasoning_content`. Total cost of the run: **$0.0025**.

| Model | Reasoning off | Reasoning on | Tool call (heading level) | JSON (heading levels) | Latency (off) |
|---|---|---|---|---|---|
| Nemotron 3.5 Lightning | OK | OK (600 tokens) | **KO** — passed the font size (24) as the level | **KO** — tagged body text as a heading, used "h1" strings | 0.6 s |
| Nemotron 3 Nano | OK | OK | OK | **KO** — tagged body text as heading level 3 | 0.7 s |
| Nemotron 3 Super | OK | OK | OK | OK | 0.6 s |
| Nemotron 3 Ultra | OK | OK | OK | OK | 0.5 s |

Decision: structure decisions go to **Super** (Ultra for whole-document review). Lightning/Nano only for
tasks with no structural judgement (page triage, language detection, cheap extraction), and their output
is checked by code. Measured again on Legible-Bench before freezing roles.

## Typst PDF/UA-1 (`spikes/spike_typst_pdfua.py`)

- typst 0.15 (Python package) compiles with `pdf_standards="ua-1"`.
- The output is tagged: Document, H1/H2, P, L/LI/Lbl/LBody, Table/THead/TR/TH/TD, Figure with /Alt, Caption,
  Link; `/Lang fr`; `/MarkInfo /Marked true`; title set.
- An image without alt text is **refused at compile time** ("PDF/UA-1 error: missing alt text"):
  Typst itself enforces part of the standard, which our fix-and-recompile loop can use.
- veraPDF validation: pending (install in progress).
