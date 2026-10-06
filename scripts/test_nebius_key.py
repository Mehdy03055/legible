"""Test rapide : vérifie que ta clé Nebius marche avec un modèle NVIDIA Nemotron.

Lancement :  python3 test_nebius.py
La clé est lue depuis NEBIUS_API_KEY, sinon demandée (saisie masquée).
"""
import getpass
import json
import os
import sys
import urllib.error
import urllib.request

BASE_URL = "https://api.tokenfactory.nebius.com/v1"


def call(path, api_key, payload=None):
    req = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(payload).encode() if payload else None,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST" if payload else "GET",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.load(resp)


def main():
    api_key = os.environ.get("NEBIUS_API_KEY") or getpass.getpass("Colle ta clé Nebius (elle ne s'affiche pas) : ").strip()
    api_key = api_key.strip().strip("'\"")
    if not api_key:
        sys.exit("Aucune clé fournie.")
    print(f"(clé reçue : {len(api_key)} caractères)")

    try:
        models = [m["id"] for m in call("/models", api_key)["data"]]
    except urllib.error.HTTPError as e:
        sys.exit(f"Erreur {e.code} : clé invalide ou pas de crédits ? {e.read().decode()[:300]}")

    nemotron = [m for m in models if "nemotron" in m.lower()]
    print(f"\n✅ Clé valide — {len(models)} modèles disponibles.")
    print("Modèles NVIDIA Nemotron :")
    for m in nemotron:
        print("  -", m)
    if not nemotron:
        sys.exit("Aucun modèle Nemotron trouvé.")

    model = nemotron[0]
    print(f"\nTest avec {model} ...")
    reply = call("/chat/completions", api_key, {
        "model": model,
        "messages": [{"role": "user", "content": "Dis bonjour en une phrase, en français."}],
        "max_tokens": 200,
    })
    print("\n🤖 Réponse :", reply["choices"][0]["message"]["content"])
    print("\n🎉 Tout marche ! Tu es prêt pour le hackathon.")


if __name__ == "__main__":
    main()
