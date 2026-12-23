"""Resume only checkpoints matching the ordered chunks, model, dimensions and version."""

import argparse
import json

import numpy as np

from src.regulations import cli_scope, scope_arg, scope_regs
from src.retrieval.artifacts import DIM, chunk_inputs, digest
from src.retrieval.embed import embed_passages


def embed_corpus(reg, batch=32):
    rows, inputs = chunk_inputs(reg)
    root = reg.output.parent
    path = root / "embeddings.npy"
    manifest = root / "manifest.json"
    previous = json.loads(manifest.read_text()) if manifest.exists() else {}
    emb = np.empty((0, DIM), dtype=np.float32)
    if path.exists() and previous == {**inputs, "vectors": digest(path)}:
        emb = np.load(path, allow_pickle=False)
        if emb.shape[1:] != (DIM,) or len(emb) > len(rows):
            raise ValueError("Invalid checkpoint")
    for start in range(len(emb), len(rows), batch):
        vectors = embed_passages([r["text"] for r in rows[start:start + batch]])
        emb = np.vstack((emb, vectors))
        tmp = path.with_suffix(".tmp.npy")
        np.save(tmp, emb)
        tmp.replace(path)
        temp_meta = manifest.with_suffix(".tmp")
        temp_meta.write_text(json.dumps({**inputs, "vectors": digest(path)}, indent=2))
        temp_meta.replace(manifest)
        print(f"{reg.slug}: {len(emb)}/{len(rows)}", flush=True)
    print(f"DONE {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    scope_arg(parser)
    for reg in scope_regs(cli_scope(parser.parse_args())):
        embed_corpus(reg)
