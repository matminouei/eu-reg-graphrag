"""
Module 4 — graph retrieval over the Neo4j knowledge graph.

Two steps that vector search can't do together:
  1. entry lookup  — a Neo4j full-text (Lucene) index over node title+text finds
     where to start (task 4.1).
  2. traversal     — follow REFERENCES from the entry nodes to pull in connected
     provisions even when their wording doesn't match the query (task 4.2).

Run:  uv run python -m src.retrieval.graph_search "your question"
"""

import re


from dotenv import load_dotenv
from src.regulations import interleave, query_args, scope_regs
from src.identifiers import node_id
from src.graph.embedded import EmbeddedGraph

load_dotenv()

FULLTEXT_INDEX = "nodeText"


def ensure_fulltext_index(driver) -> None:
    """Lucene index over the text-bearing nodes. Missing props (e.g. Paragraph
    has no title) are simply ignored by the index."""
    driver.execute_query(
        f"CREATE FULLTEXT INDEX {FULLTEXT_INDEX} IF NOT EXISTS "
        "FOR (n:Article|Annex|Paragraph|Recital) ON EACH [n.title, n.text]"
    )


# Generic + domain stopwords: in this corpus "ai"/"system" match almost every
# node, so they're noise for entry lookup.
STOPWORDS = {
    "what", "makes", "make", "made", "which", "that", "this", "the", "and", "for",
    "are", "is", "of", "to", "in", "on", "by", "with", "shall", "be", "an", "as",
    "system", "systems", "ai", "artificial", "intelligence", "use", "used", "any",
    "does", "do", "how", "when", "where", "who", "whom", "a",
}


def _lucene_clean(query: str) -> str:
    """Strip Lucene special chars and stopwords; keep a simple OR-of-words query."""
    words = re.findall(r"[A-Za-z0-9]+", query.lower())
    return " ".join(w for w in words if len(w) > 2 and w not in STOPWORDS)


_EXPLICIT_ART = re.compile(r"article\s+(\d+)", re.I)
_EXPLICIT_ANX = re.compile(r"annex\s+([ivxlc]+)\b", re.I)


def explicit_seeds(query: str) -> list[str]:
    """Node ids for provisions named directly in the query (e.g. 'Article 6' ->
    art_6). Full-text can't anchor on these reliably (it drops the number), so we
    seed them straight away."""
    seeds = [f"art_{int(m.group(1))}" for m in _EXPLICIT_ART.finditer(query)]
    seeds += [f"anx_{m.group(1).upper()}" for m in _EXPLICIT_ANX.finditer(query)]
    return seeds


def cite_from_id(nid: str) -> str:
    """Human citation from a node/paragraph id."""
    if nid.startswith("art_"):
        return f"Article {nid[4:]}"
    if nid.startswith("rct_"):
        return f"Recital {nid[4:]}"
    if nid.startswith("anx_"):
        return f"Annex {nid[4:]}"
    m = re.match(r"(\d+)\.(\d+)$", nid)  # paragraph "006.001" -> Article 6(1)
    if m:
        return f"Article {int(m.group(1))}({int(m.group(2))})"
    return nid


def entry_nodes(driver, query, celex, k=3):
    text = _lucene_clean(query)
    if not text:
        return []
    if isinstance(driver, EmbeddedGraph):
        return driver.entry_nodes(text, celex, k)
    return [r["id"] for r in driver.execute_query("""
        CALL db.index.fulltext.queryNodes('nodeText', $q) YIELD node, score
        WHERE node:Provision AND node.celex=$c
        RETURN node.id AS id ORDER BY score DESC, id LIMIT $k
    """, q=text, c=celex, k=k).records]


def seeds_for(reg, query):
    seeds = []
    for local in explicit_seeds(query):
        kind = "article" if local.startswith("art_") else "annex"
        seeds.append(node_id(reg.celex, kind, local))
    for art, para in re.findall(r"article\s+(\d+)\((\d+)\)", query, re.I):
        seeds.insert(0, node_id(reg.celex, "paragraph", f"{int(art):03d}.{int(para):03d}"))
    return seeds


def expand_from_seeds(driver, seeds, scope, max_units=10):
    """Expand article seeds into paragraphs before following one outgoing reference."""
    codes = [r.celex for r in scope_regs(scope)]
    if isinstance(driver, EmbeddedGraph):
        records = driver.expand(seeds, codes)
    else:
        records = _neo4j_expand(driver, seeds, codes)
    return _select_units(records, codes, max_units)


def _neo4j_expand(driver, seeds, codes):
    return driver.execute_query("""
        UNWIND range(0,size($ids)-1) AS rank
        MATCH (s:Provision {id:$ids[rank]}) WHERE s.celex IN $codes
        OPTIONAL MATCH (s)-[:CONTAINS]->(child:Paragraph)
        WITH rank,s,coalesce(child,s) AS source
        WHERE source.celex IN $codes
        OPTIONAL MATCH (source)-[r:REFERENCES]->(t:Provision) WHERE t.celex IN $codes
        WITH rank,s,source,collect(DISTINCT t) AS targets
        UNWIND [source] + targets AS focus
        OPTIONAL MATCH (focus)-[:CONTAINS]->(p:Paragraph)
        WITH rank,s,source,focus,coalesce(p,focus) AS unit
        WHERE unit.celex IN $codes AND unit.text IS NOT NULL
        RETURN rank,unit.id AS node_id,unit.celex AS celex,unit.citation AS citation,
               unit.text AS text,unit.provision_id AS provision_id,source.citation AS from_seed,
               focus <> source AS via_reference,focus.celex <> source.celex AS external,
               unit.position AS pos,focus.id AS focus_id, focus:Annex AS is_annex
        ORDER BY rank, external DESC, via_reference, is_annex DESC, pos, node_id
    """, ids=list(dict.fromkeys(seeds)), codes=codes).records


def _select_units(records, codes, max_units):
    groups = {c: [] for c in codes}
    seen = set()
    counts = {}
    for record in records:
        row = dict(record)
        key = row["focus_id"] if row["via_reference"] else row["rank"]
        if row["node_id"] in seen or counts.get(key, 0) >= 4:
            continue
        seen.add(row["node_id"])
        counts[key] = counts.get(key, 0) + 1
        groups[row["celex"]].append(row)
    return interleave(groups.values())[:max_units]


def graph_retrieve(driver, query, scope=None, k_entry=3, max_units=10, vector_seeds=()):
    regs = scope_regs(scope)
    # "CRA Article 12" should not also seed AI Act Article 12 when comparing laws.
    explicit_groups = []
    for reg in regs:
        text = query
        for other in regs:
            if other != reg:
                names = "|".join(re.escape(a) for a in other.aliases)
                text = re.sub(rf"\b(?:{names})[, ]+?(?:Article\s+\d+(?:\(\d+\))?|Annex\s+[IVXLCDM]+)\b",
                              " ", text, flags=re.I)
        explicit_groups.append(seeds_for(reg, text))
    explicit = interleave(explicit_groups)
    keywords = interleave([entry_nodes(driver, query, reg.celex, k_entry) for reg in regs])
    return expand_from_seeds(driver, explicit + list(vector_seeds) + keywords, scope, max_units)


if __name__ == "__main__":
    from src.graph.build_graph import connect

    query, scope = query_args()
    with connect() as driver:
        ensure_fulltext_index(driver)
        for u in graph_retrieve(driver, query, scope):
            print(u["citation"], "via " + u["from_seed"] if u["via_reference"] else "", u["text"][:100])
