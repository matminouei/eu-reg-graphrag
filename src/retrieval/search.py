"""Semantic retrieval with a reserved share of results for every selected law."""

from src.regulations import interleave, query_args, scope_regs
from src.retrieval.embed import embed_query
from src.retrieval.index import COLLECTION, get_client, where


def search(query: str, k: int = 5, scope=None) -> list:
    qv = embed_query(query).tolist()
    groups = [get_client().query_points(
        COLLECTION, query=qv, limit=k, with_payload=True, query_filter=where(celex=reg.celex)
    ).points for reg in scope_regs(scope)]
    if not all(groups):
        raise ValueError("Missing selected regulation. Run src.retrieval.index for the requested scope.")
    return interleave(groups)[:max(k, len(groups))]


def hit_unit(hit):
    p = hit.payload
    return {"citation": p["citation"], "text": p["text"], "score": round(hit.score, 3),
            "celex": p["celex"], "provision_id": p["provision_id"], "node_id": p["node_id"]}


if __name__ == "__main__":
    query, scope = query_args()
    for h in search(query, scope=scope):
        print(f"{h.score:.3f} {h.payload['citation']} {h.payload['text'][:140]}")
