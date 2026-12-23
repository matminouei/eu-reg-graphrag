"""Update one corpus at a time in the shared, separately stored Qdrant index."""

import argparse
import atexit
import os
import threading

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchValue, PointStruct, VectorParams

from src.identifiers import point_id
from src.regulations import cli_scope, scope_arg, scope_regs
from src.retrieval.artifacts import DIM, load_artifacts

COLLECTION = "eu_regulations"
_client = None
_lock = threading.Lock()


def get_client():
    global _client
    with _lock:
        if _client is None:
            _client = QdrantClient(path=os.getenv("QDRANT_PATH", "data/qdrant_multi"))
            atexit.register(_client.close)
    return _client


def where(**fields):
    return Filter(must=[FieldCondition(key=k, match=MatchValue(value=v)) for k, v in fields.items()])


def version(meta):
    return ":".join(meta[key] for key in ("document", "chunks", "vectors"))


def current(client, reg, meta):
    if not client.collection_exists(COLLECTION):
        return False
    total = client.count(COLLECTION, count_filter=where(celex=reg.celex)).count
    matching = client.count(COLLECTION, count_filter=where(celex=reg.celex, version=version(meta))).count
    return total == matching == meta["count"]


def build_index(scope=None, *, only_missing=False, client=None):
    client = client or get_client()
    for reg in scope_regs(scope):
        rows, vectors, meta = load_artifacts(reg)
        if only_missing and current(client, reg, meta):
            continue
        if not client.collection_exists(COLLECTION):
            client.create_collection(COLLECTION, vectors_config=VectorParams(size=DIM, distance=Distance.COSINE))
        points = [PointStruct(id=point_id(r["chunk_id"]), vector=v.tolist(),
                              payload={**r, "version": version(meta)})
                  for r, v in zip(rows, vectors, strict=True)]
        ids = {p.id for p in points}
        if len(ids) != len(points) or any(not r["chunk_id"].startswith(reg.celex + ":") for r in rows):
            raise ValueError("Invalid point identities")
        client.upsert(COLLECTION, points=points, wait=True)
        stored = client.retrieve(COLLECTION, ids=list(ids), with_payload=True)
        if len(stored) != len(ids) or any(p.payload["version"] != version(meta) for p in stored):
            raise RuntimeError("Failed to verify updated points")
        stale = []
        offset = None
        while True:
            batch, offset = client.scroll(COLLECTION, scroll_filter=where(celex=reg.celex),
                                          limit=512, offset=offset, with_payload=False)
            stale.extend(p.id for p in batch if p.id not in ids)
            if offset is None:
                break
        if stale:
            client.delete(COLLECTION, points_selector=stale, wait=True)
        if not current(client, reg, meta):
            raise RuntimeError(f"Index verification failed for {reg.slug}")
        print(f"{reg.slug}: {len(ids)} verified points")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    scope_arg(parser)
    build_index(cli_scope(parser.parse_args()))
