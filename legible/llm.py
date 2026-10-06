"""Nemotron on Nebius Token Factory: one entry point with reasoning control and cost tracking."""
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MODELS = {
    "lightning": "nvidia/Nemotron-3_5-Lightning",
    "nano": "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B",
    "super": "nvidia/nemotron-3-super-120b-a12b",
    "ultra": "nvidia/Nemotron-3-Ultra-550b-a55b",
}

# USD per million tokens (input, output), Token Factory catalog, October 2026.
PRICES = {
    MODELS["lightning"]: (0.06, 0.24),
    MODELS["nano"]: (0.06, 0.24),
    MODELS["super"]: (0.30, 0.90),
    MODELS["ultra"]: (1.00, 3.00),
    # vision models (image → description), Token Factory catalog, October 2026
    "zai-org/GLM-5.3-Flash": (0.15, 0.50),
    "deepseek-ai/DeepSeek-V4.1-Flash": (0.30, 1.20),
    "Qwen/Qwen3.8-27B": (0.45, 3.00),
    "openbmb/MiniCPM-V-4_5": (0.66, 1.11),
    "moonshotai/Kimi-K2.6": (0.95, 4.00),
}

THINK_RE = re.compile(r"<think>(.*?)</think>", re.S)


@dataclass
class Result:
    model: str
    text: str
    reasoning: str = ""
    tool_calls: list = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0

    @property
    def cost(self):
        pin, pout = PRICES.get(self.model, (0, 0))
        return (self.prompt_tokens * pin + self.completion_tokens * pout) / 1e6


_client = None


def client():
    global _client
    if _client is None:
        key = os.environ.get("NEBIUS_API_KEY")
        if not key:
            raise RuntimeError("NEBIUS_API_KEY manquante : lance scripts/setup_keys.py")
        _client = OpenAI(base_url=os.environ.get("NEBIUS_BASE_URL", "https://api.tokenfactory.nebius.com/v1/"),
                         api_key=key, timeout=180)
    return _client


def reasoning_kwargs(mode, budget=None):
    """mode: 'off' | 'low' | 'on'. Passed through chat_template_kwargs (Nemotron 3 convention)."""
    kw = {"enable_thinking": mode != "off"}
    if mode == "low":
        kw["low_effort"] = True
    if budget and mode != "off":
        kw["reasoning_budget"] = budget
    return {"chat_template_kwargs": kw}


def chat(role, messages, reasoning="off", budget=None, tools=None, response_format=None,
         max_tokens=2048, temperature=0.2):
    model = MODELS.get(role, role)
    kwargs = dict(model=model, messages=messages, max_tokens=max_tokens, temperature=temperature)
    if model.startswith("nvidia/"):
        kwargs["extra_body"] = reasoning_kwargs(reasoning, budget)
    if tools:
        kwargs["tools"] = tools
    if response_format:
        kwargs["response_format"] = response_format
    t0 = time.time()
    resp = client().chat.completions.create(**kwargs)
    latency = time.time() - t0
    msg = resp.choices[0].message
    text = msg.content or ""
    extra = getattr(msg, "model_extra", None) or {}
    reasoning_text = getattr(msg, "reasoning_content", None) or extra.get("reasoning_content") or extra.get("reasoning") or ""
    inline = THINK_RE.findall(text)
    if inline:
        reasoning_text = reasoning_text or "\n".join(inline)
        text = THINK_RE.sub("", text)
    usage = resp.usage
    return Result(model=model, text=text.strip(), reasoning=reasoning_text or "",
                  tool_calls=list(msg.tool_calls or []),
                  prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                  completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                  latency_s=latency)
