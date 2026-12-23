"""Write one document with typed identities in a single transaction."""

from src.identifiers import node_id


def structure(doc, reg):
    if doc["celex"] != reg.celex:
        raise ValueError("Wrong document for registry entry")
    groups = {label: [] for label in ("Article", "Paragraph", "Recital", "Annex")}

    def add(kind, anchor, citation, **properties):
        uid = node_id(reg.celex, kind.lower(), anchor)
        groups[kind].append(dict(id=uid, local_id=anchor, celex=reg.celex,
                                  citation=f"{reg.aliases[0]}, {citation}",
                                  provision_id=uid, **properties))
        return uid

    for a in doc["articles"]:
        parent = add("Article", a["id"], a["label"], number=a["number"],
                     title=a["title"], label=a["label"])
        for order, p in enumerate(a["paragraphs"]):
            suffix = f"({p['number']})" if p["number"] else ""
            add("Paragraph", p["para_id"], a["label"] + suffix, number=p["number"],
                text=p["text"], position=order, article=a["number"])
            groups["Paragraph"][-1]["provision_id"] = parent
    for r in doc["recitals"]:
        add("Recital", f"rct_{r['number']}", f"Recital {r['number']}", number=r["number"], text=r["text"])
    for a in doc["annexes"]:
        add("Annex", a["id"], f"Annex {a['roman']}", roman=a["roman"], title=a["title"], text=a["text"])
    return groups


def load_structure(tx, doc, reg, version):
    groups = structure(doc, reg)
    ids = [row["id"] for rows in groups.values() for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate graph identifier")
    tx.run("""
        MERGE (d:Document {celex:$celex})
        SET d.title=$title, d.source_url=$url, d.version=$version, d.schema_version=2
    """, celex=reg.celex, title=reg.title, url=reg.source_url, version=version).consume()
    # Restrict stale-node removal to our own labelled nodes of this document.
    tx.run("""
        MATCH (n:Provision {celex:$celex}) WHERE NOT n.id IN $ids DETACH DELETE n
    """, celex=reg.celex, ids=ids).consume()
    for label, rows in groups.items():
        parent = ("(parent:Article {id:row.provision_id})" if label == "Paragraph"
                  else "(parent:Document {celex:row.celex})")
        result = tx.run(f"""
            UNWIND $rows AS row MATCH {parent}
            MERGE (n:{label}:Provision {{id:row.id}})
            SET n += row
            MERGE (parent)-[:CONTAINS]->(n)
            RETURN count(n) AS total
        """, rows=rows).single()
        if result["total"] != len(rows):
            raise ValueError(f"{label} parent mismatch")
