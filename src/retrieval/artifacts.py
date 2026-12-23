"""Per-regulation input validation and versioned artifact paths."""

import hashlib
import json

import numpy as np

from src.retrieval.embed import MODEL_NAME

DIM = 384
VERSION = 1


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_document(reg):
    doc = json.loads(reg.output.read_text(encoding="utf-8"))
    if doc["celex"] != reg.celex or doc["title"] != reg.title:
        raise ValueError(f"{reg.output}: unexpected document identity")
    return doc


def chunk_inputs(reg):
    root = reg.output.parent
    path = root / "chunks.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    meta = json.loads((root / "chunks.meta.json").read_text())
    version = digest(reg.output)
    if meta != {"document": version, "chunks": digest(path), "version": VERSION}:
        raise ValueError(f"{reg.slug}: rerun chunk after document or chunk changes")
    if not rows or any(r["celex"] != reg.celex for r in rows):
        raise ValueError(f"{reg.slug}: wrong or empty chunk set")
    return rows, {**meta, "celex": reg.celex, "model": MODEL_NAME, "dimensions": DIM,
                  "count": len(rows), "articles": len(read_document(reg)["articles"])}


def load_artifacts(reg):
    rows, expected = chunk_inputs(reg)
    root = reg.output.parent
    meta = json.loads((root / "manifest.json").read_text())
    path = root / "embeddings.npy"
    if meta != {**expected, "vectors": digest(path)}:
        raise ValueError(f"{reg.slug}: stale embedding manifest, rerun embed_corpus")
    vectors = np.load(path, allow_pickle=False)
    if vectors.shape != (len(rows), DIM) or not np.isfinite(vectors).all():
        raise ValueError(f"{reg.slug}: invalid embedding matrix")
    return rows, vectors, meta
