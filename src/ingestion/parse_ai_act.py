"""Compatibility entry point for the AI Act pipeline and its original output path."""

if __name__ == "__main__" and not __package__:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.ingestion import eurlex_parser as parser
from src.ingestion.eurlex_parser import cell_label_text, norm, parse_annexes, parse_paragraphs, parse_recitals
from src.regulations import load_registry

AI_ACT = load_registry()["ai_act"]
HTML_PATH = AI_ACT.source


def parse_articles(html: str) -> list[dict]:
    return parser.parse_articles(parser.read_html(html))


def parse_document(html: str) -> dict:
    return parser.parse_document(html, AI_ACT)


if __name__ == "__main__":
    parser.ingest(AI_ACT)
    legacy = AI_ACT.output.parents[1] / "ai_act.json"
    legacy.write_bytes(AI_ACT.output.read_bytes())
