"""One identity and citation convention for graph, vectors and scoring."""

from uuid import NAMESPACE_URL, uuid5


def node_id(celex, kind, anchor):
    return f"{celex}:{kind}:{anchor}"


def provision(celex, article=None, annex=None):
    if article is not None:
        return node_id(celex, "article", f"art_{article}")
    if annex is not None:
        return node_id(celex, "annex", f"anx_{annex}")
    return None


def point_id(chunk_id):
    return str(uuid5(NAMESPACE_URL, chunk_id))
