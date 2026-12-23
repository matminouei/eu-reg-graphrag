"""Combine original vector passages with scoped graph expansion."""

from src.regulations import interleave, query_args
from src.retrieval.graph_search import ensure_fulltext_index, graph_retrieve
from src.retrieval.search import hit_unit, search


def hybrid_retrieve(driver, query, scope=None, k_vec=5, k_ft=3, max_units=12):
    dense = [hit_unit(h) for h in search(query, k_vec, scope)]
    graph = graph_retrieve(driver, query, scope, k_ft, max_units, [u["node_id"] for u in dense])
    units = {}
    for u in interleave([dense, graph]):
        units.setdefault((u["citation"], u["text"]), u)
    return list(units.values())[:max_units]


if __name__ == "__main__":
    from src.graph.build_graph import connect

    query, scope = query_args()
    with connect() as driver:
        ensure_fulltext_index(driver)
        for u in hybrid_retrieve(driver, query, scope):
            print(u["citation"], u["text"][:100])
