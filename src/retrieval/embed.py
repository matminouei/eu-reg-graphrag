"""
Module 3, task 3.2 — embeddings (fastembed + BGE-small-en-v1.5).

384-dim vectors, CPU/ONNX (no PyTorch). BGE distinguishes *passages* from
*queries* — queries get an instruction prefix — so we expose both. The model is
loaded once and reused.

Run:  uv run python -m src.retrieval.embed   (loads the model + sanity check)
"""

import json
import os
import threading
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

MODEL_NAME = "BAAI/bge-small-en-v1.5"
# Persistent cache on the Linux filesystem so the ~130 MB model downloads ONCE
# and subsequent loads are seconds, not a re-download.
CACHE_DIR = str(Path.home() / ".cache" / "fastembed")
_model: TextEmbedding | None = None
_model_lock = threading.Lock()


def get_model() -> TextEmbedding:
    global _model
    if _model is None:
        with _model_lock:  # concurrent first calls must not load the model twice
            if _model is None:
                # threads = all cores: ONNX defaults can run single-threaded on CPU.
                _model = TextEmbedding(
                    model_name=MODEL_NAME, cache_dir=CACHE_DIR, threads=min(os.cpu_count() or 1, 6)
                )
    return _model


def embed_passages(texts: list[str]) -> list[np.ndarray]:
    """Embed document chunks (what we store in the index)."""
    return list(get_model().embed(texts))


def embed_query(text: str) -> np.ndarray:
    """Embed a search query (BGE adds its retrieval instruction prefix)."""
    return list(get_model().query_embed([text]))[0]


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


if __name__ == "__main__":
    import argparse
    from src.regulations import cli_scope, scope_arg, scope_regs

    parser = argparse.ArgumentParser()
    scope_arg(parser)
    for reg in scope_regs(cli_scope(parser.parse_args())):
        path = reg.output.parent / "chunks.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        example = rows[0]
        qv = embed_query(example["text"][:150])
        for row, vector in zip([example, rows[-1]], embed_passages([example["text"], rows[-1]["text"]])):
            print(row["citation"], cosine(qv, vector))
