# Feedback log (for the Devpost "feedback" section — Most Valuable Feedback prize)

Write down every friction with Token Factory, Nemotron, Tavily and NVIDIA tools as it happens: date, what we
did, what happened, what we expected, suggestion. Turn it into a structured report at submission time.

## 2026-10-06
- **Token Factory — API key display.** The key is shown once; afterwards the list shows a masked preview
  (`v1.CmIKH**_aM3IJ`) that looks copyable. A first-time user copied the preview and got
  `401 Couldn't authenticate`. Suggestion: make the preview visibly non-copyable, or add a "this is not your key" hint.
- **Nemotron — empty `content` with default reasoning.** A plain call with `max_tokens=200` and no
  `chat_template_kwargs` returned `content=None`: reasoning was on by default and used the whole budget.
  Suggestion: document the default prominently in the Token Factory quickstart, and show `enable_thinking` in the sample code.
- **Model IDs — inconsistent naming.** `nvidia/Nemotron-3_5-Lightning`, `nvidia/nemotron-3-super-120b-a12b`,
  `nvidia/Nemotron-3-Ultra-550b-a55b`: mixed casing and separators make IDs easy to mistype. Suggestion: one convention, plus aliases.
- **Nemotron 3.5 Lightning — tool arguments.** Asked to declare a heading level from a block described as
  "24 pt bold", it passed `level: 24`. Super and Ultra passed `level: 1`. (Observation, not a bug: worth a note in model guidance.)

## 2026-10-07
- **Vision models — empty answers.** Asked to describe a chart (same image, same prompt, `max_tokens=700`),
  `zai-org/GLM-5.3-Flash` and `Qwen/Qwen3.8-27B` returned an empty `content`, while
  `deepseek-ai/DeepSeek-V4.1-Flash` returned a precise description in 2.6 s. Same symptom as Nemotron with
  default reasoning: the budget goes to hidden reasoning. Suggestion: a per-model "reasoning on by default"
  flag in the catalog, and a `finish_reason`/warning when content is empty because of it.
