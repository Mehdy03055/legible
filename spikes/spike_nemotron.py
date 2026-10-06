"""Day-1 spike: does each Nemotron model on Token Factory support what Legible needs?

Checks, per model: plain answer with reasoning off, reasoning on with a budget,
tool calling, and JSON output. Prints latency, tokens and cost.

Usage: .venv/bin/python spikes/spike_nemotron.py [lightning nano super ultra]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from legible import llm  # noqa: E402

QUESTION = [{"role": "user", "content": "En une phrase : qu'est-ce que la norme PDF/UA ?"}]

TOOLS = [{
    "type": "function",
    "function": {
        "name": "set_heading",
        "description": "Déclare qu'un bloc de texte est un titre de niveau donné.",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "level": {"type": "integer", "minimum": 1, "maximum": 6}},
            "required": ["text", "level"],
        },
    },
}]
TOOL_PROMPT = [{"role": "user", "content":
                "Bloc en haut de la page 1, police 24 pt gras : « Demande d'aide au logement ». "
                "Bloc suivant, 11 pt : « Remplissez ce formulaire... ». Déclare le titre avec set_heading."}]

JSON_PROMPT = [{"role": "system", "content": "Réponds uniquement par un objet JSON."},
               {"role": "user", "content": "Blocs : [A] 'Rapport annuel 2025' 22pt gras ; [B] '1. Introduction' 14pt gras ; "
                                           "[C] 'Ce rapport présente...' 10pt. Donne {\"headings\": [{\"block\": ..., \"level\": ...}]}."}]


def run(role):
    rows = []
    def record(test, fn):
        try:
            r, ok, note = fn()
            rows.append((test, "OK" if ok else "KO", f"{r.latency_s:5.1f}s", r.prompt_tokens, r.completion_tokens,
                         f"{r.cost:.5f}$", note))
        except Exception as e:  # noqa: BLE001 — the point of a spike is to see failures
            rows.append((test, "ERREUR", "-", "-", "-", "-", str(e)[:90]))

    def off():
        r = llm.chat(role, QUESTION, reasoning="off", max_tokens=200)
        return r, bool(r.text), f"texte={len(r.text)}c raisonnement={len(r.reasoning)}c"

    def on():
        r = llm.chat(role, QUESTION, reasoning="on", budget=512, max_tokens=1200)
        return r, bool(r.text), f"texte={len(r.text)}c raisonnement={len(r.reasoning)}c"

    def tool():
        r = llm.chat(role, TOOL_PROMPT, reasoning="off", tools=TOOLS, max_tokens=300)
        calls = [(c.function.name, c.function.arguments) for c in r.tool_calls]
        ok = any(n == "set_heading" and json.loads(a).get("level") == 1 for n, a in calls)
        return r, ok, f"appels={calls}"[:90]

    def js():
        r = llm.chat(role, JSON_PROMPT, reasoning="off", response_format={"type": "json_object"}, max_tokens=300)
        data = json.loads(r.text)
        levels = {h["block"]: h["level"] for h in data.get("headings", [])}
        ok = levels.get("A") == 1 and levels.get("B") == 2 and "C" not in levels
        return r, ok, f"{levels}"

    for name, fn in [("raisonnement off", off), ("raisonnement on", on), ("appel d'outil", tool), ("sortie JSON", js)]:
        record(name, fn)
    return rows


def main():
    roles = sys.argv[1:] or ["lightning", "nano", "super", "ultra"]
    total = 0.0
    for role in roles:
        print(f"\n=== {role} ({llm.MODELS[role]})")
        for row in run(role):
            print("  {:<17} {:<6} {:>6}  in={:<5} out={:<5} {:<10} {}".format(*row))
            if isinstance(row[5], str) and row[5].endswith("$"):
                total += float(row[5][:-1])
    print(f"\nCoût total du test : {total:.4f} $")


if __name__ == "__main__":
    main()
