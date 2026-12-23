"""Registry for English EUR-Lex regulations. Paths are relative to the project root."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Regulation:
    slug: str
    celex: str
    title: str
    aliases: tuple[str, ...]
    language: str
    source: Path
    output: Path
    expected: dict[str, int]

    @property
    def source_url(self) -> str:
        return f"https://eur-lex.europa.eu/legal-content/{self.language}/TXT/HTML/?uri=CELEX:{self.celex}"


def load_registry(root: Path = ROOT) -> dict[str, Regulation]:
    registry = {}
    seen = set()
    for path in sorted((root / "regulations").glob("*/config.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        slug = data.get("slug", "")
        celex = data.get("celex", "")
        if slug in registry or celex in seen:
            raise ValueError(f"{path}: duplicate slug or CELEX ({slug}, {celex})")
        if slug != path.parent.name or not re.fullmatch(r"[a-z][a-z0-9_]*", slug):
            raise ValueError(f"{path}: invalid or mismatched slug")
        if not re.fullmatch(r"3[0-9]{4}R[0-9]{4}", celex) or data.get("language") != "EN":
            raise ValueError(f"{path}: expected an English regulation CELEX")
        source = data.get("source", "")
        if Path(source).name != source or not source.endswith(".html"):
            raise ValueError(f"{path}: source must be a filename in data/raw")
        expected = data.get("expected", {})
        if set(expected) != {"articles", "paragraphs", "recitals", "annexes"} or any(
            type(n) is not int or n < 0 for n in expected.values()
        ):
            raise ValueError(f"{path}: invalid expected counts")
        aliases = data.get("aliases")
        if not isinstance(aliases, list) or not aliases or not all(
            isinstance(s, str) and s.strip() for s in [data.get("title"), *aliases]
        ):
            raise ValueError(f"{path}: missing title or aliases")
        seen.add(celex)
        registry[slug] = Regulation(
            slug, celex, data["title"], tuple(aliases), data["language"],
            root / "data/raw" / source, root / "data/processed" / slug / "document.json",
            expected,
        )
    if not registry:
        raise ValueError(f"No regulation configurations under {root / 'regulations'}")
    return registry


def enabled() -> tuple[str, ...]:
    """The configured deployment boundary. Default to the original single-law app."""
    import os
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    return select(os.getenv("REGULATIONS", "ai_act"))


def select(value: str) -> tuple[str, ...]:
    registry = load_registry()
    keys = set(value.strip().split(","))
    if keys == {"all"}:
        return tuple(registry)
    if not keys <= registry.keys():
        raise ValueError(f"Unknown regulation(s): {keys - registry.keys()}")
    return tuple(k for k in registry if k in keys)


def scope_arg(parser):
    parser.add_argument("--regulation", help="Registered slug, comma-separated slugs or all")


def cli_scope(args) -> tuple[str, ...]:
    return select(args.regulation) if args.regulation else enabled()


def scope_regs(scope=None):
    registry = load_registry()
    if scope is None:
        scope = enabled()
    if not scope:
        raise ValueError("Choose at least one regulation")
    return [registry[k] for k in scope]


def query_args():
    import argparse
    parser = argparse.ArgumentParser()
    scope_arg(parser)
    parser.add_argument("query", nargs="+")
    args = parser.parse_args()
    return " ".join(args.query), cli_scope(args)


def interleave(groups):
    from itertools import zip_longest
    return [v for batch in zip_longest(*groups) for v in batch if v is not None]
