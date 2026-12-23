"""Extract scoped mentions, store unresolved targets and materialize graph edges.

The original single-document functions reproduce the historical benchmark only.
Run python -m src.graph.build_graph to load the graph.
"""

import json
import re
from collections import defaultdict

from src.identifiers import node_id

# "of Regulation/Directive/Decision" right after the number => external, skip.
_EXTERNAL = r"(\s+of\s+(?:Regulation|Directive|Decision))?"
ART = re.compile(r"Article\s+(\d+)(?:\((\d+)\))?(?:,\s*point\s*\([a-z]+\))?" + _EXTERNAL)
ART_RANGE = re.compile(r"Articles\s+(\d+)\s+to\s+(\d+)" + _EXTERNAL)
ANNEX = re.compile(r"Annex\s+([IVXLC]+)" + _EXTERNAL)


def extract_refs(text: str, valid_articles: set, valid_annexes: set,
                 own_article: int | None) -> list[tuple]:
    """Return (target_label, target_id, raw, kind) tuples for one text unit."""
    out = []

    for m in ART.finditer(text):
        if m.group(3):                       # " of Regulation/Directive ..." -> external
            continue
        num = int(m.group(1))
        if num not in valid_articles or num == own_article:
            continue
        out.append(("Article", f"art_{num}", m.group(0).strip(), "article"))

    for m in ART_RANGE.finditer(text):
        if m.group(3):
            continue
        for num in range(int(m.group(1)), int(m.group(2)) + 1):
            if num in valid_articles and num != own_article:
                out.append(("Article", f"art_{num}", m.group(0).strip(), "article-range"))

    for m in ANNEX.finditer(text):
        if m.group(2):
            continue
        roman = m.group(1)
        if roman in valid_annexes:
            out.append(("Annex", f"anx_{roman}", f"Annex {roman}", "annex"))

    return out


def build_edges(doc: dict) -> dict:
    """Group edges by (source_label, target_label) so each can load with explicit
    labels (one UNWIND query per combo)."""
    valid_articles = {a["number"] for a in doc["articles"]}
    valid_annexes = {a["roman"] for a in doc["annexes"]}
    groups = defaultdict(list)

    # Sources: paragraphs (own_article known) and annexes (no own article).
    for a in doc["articles"]:
        for p in a["paragraphs"]:
            for tlabel, tid, raw, kind in extract_refs(
                p["text"], valid_articles, valid_annexes, a["number"]
            ):
                groups[("Paragraph", tlabel)].append(
                    {"source_id": p["para_id"], "target_id": tid, "raw": raw, "kind": kind}
                )
    for x in doc["annexes"]:
        for tlabel, tid, raw, kind in extract_refs(
            x["text"], valid_articles, valid_annexes, None
        ):
            groups[("Annex", tlabel)].append(
                {"source_id": x["id"], "target_id": tid, "raw": raw, "kind": kind}
            )
    return groups


# The original extract_refs/build_edges above reproduce the single-law benchmark.
# The production loader retains mentions even when the target has not been loaded.
_ARTICLE = r"\d+(?:\(\d+\))?(?:,\s*points?\s*\([a-z]+\))?"
_SEPARATOR = r"(?:,\s*(?:(?:and|or)\s+)?|\s+(?:and|or|to)\s+)"
_REFERENCE = re.compile(
    rf"\b(?:Articles?\s+(?P<articles>{_ARTICLE}(?:{_SEPARATOR}{_ARTICLE})*)"
    rf"|Annex(?:es)?\s+(?P<annexes>[IVXLCDM]+\b(?:{_SEPARATOR}[IVXLCDM]+\b)*))"
    r"(?P<external>\s+(?:of|to)\s+(?:(?:that|the|Delegated|Implementing)\s+)*"
    r"(?:Regulation|Directive|Decision)\b(?:\s+\(\w+\))?(?:\s+No)?(?:\s+\d+/\d+)?)?"
)
_EU = re.compile(r"Regulation \(EU\) (\d{4})/(\d+)\b")


def mentions(text, celex, own=None):
    for match in _REFERENCE.finditer(text):
        qualifier = match["external"]
        target = celex
        if qualifier:
            identity = _EU.search(qualifier)
            target = f"3{identity[1]}R{int(identity[2]):04d}" if identity else None
        articles = match["articles"]
        if articles:
            values = []
            end = 0
            for part in re.finditer(_ARTICLE, articles):
                number = int(re.match(r"\d+", part[0])[0])
                if articles[end:part.start()].strip() == "to" and values:
                    if 0 < number - values[-1] <= 1000:
                        values.extend(range(values[-1] + 1, number))
                values.append(number)
                end = part.end()
            anchors = [("article", f"art_{n}") for n in values if target != celex or n != own]
        else:
            anchors = [("annex", f"anx_{n}") for n in re.findall(r"[IVXLCDM]+", match["annexes"])]
        for kind, anchor in anchors:
            yield {"raw": match[0], "offset": match.start(), "target_celex": target,
                   "target_id": node_id(target, kind, anchor) if target else None,
                   "local_id": anchor, "scope": "internal" if target == celex else "external"}


def document_mentions(doc):
    celex = doc["celex"]
    for a in doc["articles"]:
        for p in a["paragraphs"]:
            for ref in mentions(p["text"], celex, a["number"]):
                yield {"source_id": node_id(celex, "paragraph", p["para_id"]), **ref}
    for annex in doc["annexes"]:
        for ref in mentions(annex["text"], celex):
            yield {"source_id": node_id(celex, "annex", annex["id"]), **ref}


def load_references(tx, doc):
    refs = list(document_mentions(doc))
    tx.run("""
        MATCH (d:Document {celex:$celex}) SET d.mentions=$mentions
    """, celex=doc["celex"], mentions=json.dumps(refs, ensure_ascii=False)).consume()


def resolve_references(tx):
    """Re-resolve pending mentions in either load order, replacing only managed edges."""
    docs = list(tx.run("MATCH (d:Document {schema_version:2}) RETURN d.celex AS c, d.mentions AS refs"))
    for d in docs:
        refs = json.loads(d["refs"])
        tx.run("""
            MATCH (:Provision {celex:$c})-[r:REFERENCES {managed:true}]->() DELETE r
        """, c=d["c"]).consume()
        resolved = tx.run("""
            UNWIND $rows AS row
            MATCH (s:Provision {id:row.source_id}), (t:Provision {id:row.target_id})
            WITH s,t,row.scope AS scope,collect(row.raw) AS phrases,collect(row.offset) AS offsets
            MERGE (s)-[r:REFERENCES {managed:true}]->(t)
            SET r.scope=scope, r.raw=phrases[0], r.mentions=phrases, r.offsets=offsets
            RETURN s.id AS source, t.id AS target
        """, rows=[r for r in refs if r["target_id"]])
        pairs = {(r["source"], r["target"]) for r in resolved}
        pending = [r for r in refs if (r["source_id"], r["target_id"]) not in pairs]
        tx.run("MATCH (d:Document {celex:$c}) SET d.unresolved=$pending",
               c=d["c"], pending=json.dumps(pending, ensure_ascii=False)).consume()
        print(f"{d['c']}: {len(pairs)} edges, {len(pending)} unresolved mentions")
