"""Write API keys to .env without ever displaying them.

Usage: .venv/bin/python scripts/setup_keys.py
Press Enter to keep an existing value.
"""
import getpass
import os
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / ".env"
KEYS = [
    ("NEBIUS_API_KEY", "Clé Nebius Token Factory"),
    ("TAVILY_API_KEY", "Clé Tavily (Entrée pour passer)"),
    ("ADOBE_CLIENT_ID", "Adobe PDF Services — Client ID (Entrée pour passer)"),
    ("ADOBE_CLIENT_SECRET", "Adobe PDF Services — Client Secret (Entrée pour passer)"),
]


def load(path):
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def main():
    values = load(ENV)
    values.setdefault("NEBIUS_BASE_URL", "https://api.tokenfactory.nebius.com/v1/")
    for key, label in KEYS:
        current = " (déjà enregistrée)" if values.get(key) else ""
        typed = getpass.getpass(f"{label}{current} : ").strip().strip("'\"")
        if typed:
            values[key] = typed
            print(f"  {key} enregistrée ({len(typed)} caractères)")
    ENV.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    os.chmod(ENV, 0o600)
    print(f"OK : {ENV.name} écrit (lisible par toi seul, ignoré par git).")


if __name__ == "__main__":
    main()
