"""Store the Adobe PDF Services credentials (used only for the Adobe Auto-Tag comparison).

Checks each value's format before saving, then asks Adobe for an access token to
prove the pair works. Values are typed hidden and never printed.

Usage: .venv/bin/python scripts/setup_adobe.py
"""
import getpass
import os
import re
from pathlib import Path

import httpx

ENV = Path(__file__).resolve().parent.parent / ".env"
TOKEN_URL = "https://pdf-services.adobe.io/token"


def load():
    values = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def ask(label, check, hint, others):
    while True:
        v = getpass.getpass(f"{label} : ").strip().strip("'\"")
        if not v:
            print("  (vide, recommence)")
        elif v in others:
            print("  ✗ C'est la même valeur qu'une autre clé déjà enregistrée : le presse-papiers n'a pas changé. Recopie depuis Adobe.")
        elif not check(v):
            print(f"  ✗ Format inattendu ({len(v)} caractères). {hint}")
        else:
            print(f"  ✓ format correct ({len(v)} caractères)")
            return v


def main():
    values = load()
    others = {values.get("NEBIUS_API_KEY"), values.get("TAVILY_API_KEY")} - {None, ""}
    print("Page Adobe : Projet → OAuth Server-to-Server.")
    cid = ask("1) Client ID (icône copier à côté de « Client ID »)",
              lambda v: re.fullmatch(r"[0-9a-f]{32}", v) is not None,
              "Le Client ID fait 32 caractères (chiffres et lettres a-f).", others)
    secret = ask("2) Client Secret (bouton « Retrieve client secret », puis copier)",
                 lambda v: len(v) >= 20 and not v.startswith("tvly-"),
                 "Le secret est plus long et ne commence pas par tvly-.", others | {cid})
    r = httpx.post(TOKEN_URL, data={"client_id": cid, "client_secret": secret}, timeout=30)
    if r.status_code == 200 and "access_token" in r.json():
        values["ADOBE_CLIENT_ID"], values["ADOBE_CLIENT_SECRET"] = cid, secret
        ENV.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
        os.chmod(ENV, 0o600)
        print("✓ Adobe a accepté les identifiants. Enregistrés dans .env.")
    else:
        print(f"✗ Adobe refuse ces identifiants (code {r.status_code}). Rien n'a été enregistré : relance le script.")


if __name__ == "__main__":
    main()
