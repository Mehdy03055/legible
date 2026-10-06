"""Figures: render the region, let a vision model describe it, let Nemotron write the alt text.

The vision model sees; Nemotron decides what the image is for in this document
(alt text written for the reader's purpose, decorative images flagged, charts
turned into data tables).
"""
import base64
import io
import json

import pypdfium2 as pdfium

from . import llm

VISION_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"  # best of 3 on a chart: GLM-5.3-Flash and Qwen3.8 returned empty text

DESCRIBE = ("Describe this image from a document precisely and factually, for someone who cannot see it. "
            "If it is a chart: chart type, axes, units, series and the key values you can read. "
            "If it is a photo or illustration: subject and relevant details. If it only decorates (lines, "
            "ornaments, background), answer exactly: DECORATIVE.")


def render_region(pdf_path, page_no, bbox, scale=2.0, pad=4):
    pdf = pdfium.PdfDocument(str(pdf_path))
    page = pdf[page_no - 1]
    img = page.render(scale=scale).to_pil()
    x0, top, x1, bottom = bbox
    box = (max(0, int((x0 - pad) * scale)), max(0, int((top - pad) * scale)),
           min(img.width, int((x1 + pad) * scale)), min(img.height, int((bottom + pad) * scale)))
    return img.crop(box)


def describe(image, model=VISION_MODEL):
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    msgs = [{"role": "user", "content": [{"type": "text", "text": DESCRIBE},
                                         {"type": "image_url", "image_url": {"url": uri}}]}]
    return llm.chat(model, msgs, max_tokens=700, temperature=0.1)


ALT_SYSTEM = """You write alternative text for images in an accessible document (WCAG 2.1).
Input: a visual description of the image, words found inside it, its caption and nearby text, the document language.
Return JSON: {"decorative": bool, "alt": "...", "data_table": [[...], ...] or null}
- alt: in the document language, at most 250 characters, says what the image conveys in this document
  (its purpose), not "image of". Do not repeat the caption word for word.
- decorative: true only for ornaments, separators or backgrounds that carry no information.
- data_table: for charts, the values as a table (header row first) when they can be read; otherwise null."""


def alt_text(description, inner_text, caption, context, lang, role="super"):
    user = (f"Document language: {lang}\nVisual description: {description}\nWords inside the image: {inner_text or '-'}\n"
            f"Caption: {caption or '-'}\nNearby text: {context[:600] or '-'}")
    res = llm.chat(role, [{"role": "system", "content": ALT_SYSTEM}, {"role": "user", "content": user}],
                   response_format={"type": "json_object"}, max_tokens=900, temperature=0.1)
    return json.loads(res.text), res
