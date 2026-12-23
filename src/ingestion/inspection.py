"""Common argument handling for the three HTML inspection commands."""

import argparse

if not __package__:  # Also support python src/ingestion/inspect_*.py.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.ingestion.eurlex_parser import read_html
from src.regulations import load_registry


def inspect_source(*, article=False):
    registry = load_registry()
    parser = argparse.ArgumentParser()
    parser.add_argument("--regulation", choices=registry, default="ai_act")
    if article:
        parser.add_argument("--article", type=int, default=6)
    args = parser.parse_args()
    source = registry[args.regulation].source
    soup = read_html(source.read_text(encoding="utf-8"))
    if article and not soup.find(id=f"art_{args.article}"):
        parser.error(f"Article {args.article} not found in {args.regulation}")
    return soup, args
