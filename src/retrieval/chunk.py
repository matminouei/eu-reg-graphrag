"""
Split a registered regulation into scoped retrieval passages.

Granularity = the natural legal unit:
  - article paragraph -> one chunk (points stay inline)
  - recital           -> one chunk (tagged, never cited as a binding rule)
  - annex item        -> one chunk (so Annex III's 8 categories aren't one blob)

Every chunk carries `node_id` = the graph node it maps to (paragraph id,
recital id, or annex id). That shared id is the bridge to the knowledge graph
for hybrid retrieval later. Output is gitignored JSONL for inspection.

Run:  uv run python -m src.retrieval.chunk
"""

import json

# Paragraphs longer than this (chars) risk truncation at BGE's 512-token limit,
# so if they have points we split them into one chunk per point. ~1500 chars is
# comfortably under the limit; short paragraphs stay whole.
LONG_PARA = 1500
LEAD_CHARS = 200  # how much of the paragraph's lead to prepend for context


def _lead(text: str, points: list[dict]) -> str:
    """The paragraph's prose with its point bodies removed — the intro/context
    we prepend to each point chunk so it still embeds well on its own."""
    lead = text
    for pt in points:
        lead = lead.replace(f"{pt['label']} {pt['text']}", " ")
    return " ".join(lead.split())


def build_chunks(doc: dict) -> list[dict]:
    """Historical passage layout for regression tests and the article/recital pass."""
    celex, url = doc["celex"], doc["source_url"]
    base = {"celex": celex, "source_url": url}
    chunks = []

    # Article paragraphs. Long, point-heavy paragraphs (e.g. Article 3's 68
    # definitions) get split into one chunk per point so each is independently
    # searchable instead of one blob the embedder truncates at 512 tokens.
    for a in doc["articles"]:
        for p in a["paragraphs"]:
            if not p["text"].strip():
                continue
            cite = f"Article {a['number']}" + (f"({p['number']})" if p["number"] else "")
            common = {
                **base, "node_id": p["para_id"], "article": a["number"],
                "article_title": a["title"], "paragraph": p["number"],
            }
            if p["points"] and len(p["text"]) > LONG_PARA:
                lead = _lead(p["text"], p["points"])[:LEAD_CHARS]
                for i, pt in enumerate(p["points"], 1):
                    chunks.append({
                        **common,
                        "chunk_id": f"{p['para_id']}#p{i}",
                        "node_type": "point",
                        "citation": f"{cite} {pt['label']}".strip(),
                        # prepend article title + lead so the point has context
                        "text": f"{a['title']}. {lead} {pt['label']} {pt['text']}".strip(),
                    })
            else:
                chunks.append({
                    **common,
                    "chunk_id": p["para_id"],
                    "node_type": "paragraph",
                    "citation": cite,
                    "text": p["text"],
                })

    # Recitals.
    for r in doc["recitals"]:
        chunks.append({
            **base,
            "chunk_id": f"rct_{r['number']}",
            "node_id": f"rct_{r['number']}",
            "node_type": "recital",
            "citation": f"Recital {r['number']}",
            "text": r["text"],
        })

    # Annexes: one chunk per item; whole annex when it has no items.
    for x in doc["annexes"]:
        if x["items"]:
            for i, it in enumerate(x["items"], 1):
                chunks.append({
                    **base,
                    "chunk_id": f"{x['id']}#{i}",
                    "node_id": x["id"],
                    "node_type": "annex_item",
                    "annex": x["roman"],
                    "annex_title": x["title"],
                    "citation": f"Annex {x['roman']}, {it['label']}",
                    "text": f"{it['label']} {it['text']}",
                })
        else:
            chunks.append({
                **base,
                "chunk_id": x["id"],
                "node_id": x["id"],
                "node_type": "annex",
                "annex": x["roman"],
                "annex_title": x["title"],
                "citation": f"Annex {x['roman']}",
                "text": x["text"],
            })

    return chunks


def split_text(text, tokenizer, prefix=""):
    """Keep entire passages within the encoder and generation budgets."""
    remaining = text.strip()
    while remaining:
        end = min(len(remaining), 2000 - len(prefix))
        while True:
            encoded = tokenizer.encode(prefix + remaining[:end])
            if not encoded.overflowing and len(encoded.ids) <= 510:
                break
            end = end * 3 // 4
            if end < 1:
                raise ValueError("Passage prefix exceeds token budget")
        if end < len(remaining):
            for boundary in ("\n", ". ", " "):
                pos = remaining.rfind(boundary, end // 2, end)
                if pos >= 0:
                    end = pos + len(boundary)
                    break
        yield prefix + remaining[:end].strip()
        remaining = remaining[end:].lstrip()


def scoped_chunks(doc, reg, tokenizer):
    """Reuse paragraph/recital extraction and recover annex hierarchy from ordered blocks."""
    from src.identifiers import node_id, provision

    def emit(row, anchor, kind, suffix="", prefix=""):
        nid = node_id(reg.celex, kind, anchor)
        parts = list(split_text(row["text"], tokenizer, prefix))
        for i, body in enumerate(parts, 1):
            segment = f":segment_{i}" if len(parts) > 1 else ""
            yield {**row, "text": body, "celex": reg.celex, "source_url": reg.source_url,
                   "regulation": reg.slug, "node_id": nid, "chunk_id": nid + suffix + segment,
                   "provision_id": provision(reg.celex, row.get("article"), row.get("annex")) or nid,
                   "citation": f"{reg.aliases[0]}, {row['citation']}"}

    for row in build_chunks({**doc, "annexes": []}):
        kind = "recital" if row["node_type"] == "recital" else "paragraph"
        yield from emit(row, row["node_id"], kind, row["chunk_id"][len(row["node_id"]):])

    for annex in doc["annexes"]:
        heading = ""
        intro = ""
        for i, block in enumerate(annex["blocks"]):
            if block["kind"] == "heading":
                heading, intro = block["text"], ""
                continue
            lines = [block["text"]]
            if block["kind"] == "table" and not block["data_table"]:
                lines = [" ".join(v for v in cells if v) for cells in block["rows"]] or lines
            for j, line in enumerate(lines):
                if not line.strip():
                    continue
                label = ""
                if block["kind"] == "table" and not block["data_table"] and block["rows"]:
                    label = next((v for v in block["rows"][j] if v), "")
                    if len(label) > 30:
                        label = ""
                citation = ", ".join(filter(None, [f"Annex {annex['roman']}", heading, label]))
                prefix = " ".join(filter(None, [annex["title"], heading, intro]))[:450] + " "
                row = {"node_type": "annex_item", "citation": citation, "annex": annex["roman"],
                       "section": heading, "annex_title": annex["title"], "text": line}
                yield from emit(row, annex["id"], "annex", f":block_{i}:row_{j}", prefix)
            if block["kind"] == "prose":
                intro = block["text"][:180]


def write_chunks(reg):
    from src.retrieval.artifacts import VERSION, digest, read_document
    from src.retrieval.embed import get_model

    doc = read_document(reg)
    tokenizer = get_model().model.tokenizer
    rows = list(scoped_chunks(doc, reg, tokenizer))
    if not rows or len({r["chunk_id"] for r in rows}) != len(rows):
        raise ValueError("Empty or duplicate chunks")
    out = reg.output.parent / "chunks.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    meta = {"document": digest(reg.output), "chunks": digest(out), "version": VERSION}
    (out.parent / "chunks.meta.json").write_text(json.dumps(meta))
    print(f"{len(rows)} chunks -> {out}")


if __name__ == "__main__":
    import argparse
    from src.regulations import cli_scope, scope_arg, scope_regs

    parser = argparse.ArgumentParser()
    scope_arg(parser)
    for reg in scope_regs(cli_scope(parser.parse_args())):
        write_chunks(reg)
