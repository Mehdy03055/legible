"""CLI: .venv/bin/python -m legible convert input.pdf [-o out/name] [--model super] [--reasoning off|low|on]"""
import argparse
import json
from pathlib import Path

from .pipeline import convert


def main():
    ap = argparse.ArgumentParser(prog="legible")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("convert", help="rebuild a PDF as an accessible PDF/UA-1")
    c.add_argument("pdf")
    c.add_argument("-o", "--out")
    c.add_argument("--model", default="super")
    c.add_argument("--reasoning", default="off", choices=["off", "low", "on"])
    args = ap.parse_args()
    out = args.out or f"out/{Path(args.pdf).stem}"
    report = convert(args.pdf, out, role=args.model, reasoning=args.reasoning)
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
