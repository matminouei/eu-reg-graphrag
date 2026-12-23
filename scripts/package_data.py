"""Stage only the requested public artifacts for Docker or Spaces."""

import argparse
import json
import shutil
import tomllib
from pathlib import Path


def stage(root, target, selection):
    available = {p.parent.name for p in (root / "regulations").glob("*/config.toml")}
    selected = sorted(available if selection == "all" else set(selection.split(",")))
    if not selected or not set(selected) <= available:
        raise ValueError(f"Unknown regulation selection {selection}")
    scopes = selected + (["+".join(selected)] if len(selected) > 1 else [])
    for slug in selected:
        reg = tomllib.loads((root / "regulations" / slug / "config.toml").read_text())
        folder = Path("data/processed") / slug
        if json.loads((root / folder / "manifest.json").read_text())["celex"] != reg["celex"]:
            raise ValueError(f"Wrong manifest for {slug}")
        (target / folder).mkdir(parents=True, exist_ok=True)
        for name in ("document.json", "chunks.jsonl", "chunks.meta.json", "embeddings.npy", "manifest.json"):
            shutil.copyfile(root / folder / name, target / folder / name)
    for scope in scopes:
        cache = Path("data/cache") / scope / "sample_answers.json"
        if (root / cache).is_file():
            (target / cache).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / cache, target / cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument("--regulation", required=True)
    args = parser.parse_args()
    stage(Path.cwd(), args.target, args.regulation)
