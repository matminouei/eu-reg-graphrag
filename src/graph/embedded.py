"""Read-only, process-local provision graph with SQLite FTS5 entry lookup."""

import sqlite3
import threading
from collections import defaultdict

from src.graph.load_references import document_mentions
from src.graph.load_structure import structure
from src.retrieval.artifacts import digest, read_document


class EmbeddedGraph:
    def __init__(self, regs):
        self.nodes = {}
        self.children = defaultdict(list)
        self.links = defaultdict(set)
        self.versions = {}
        self.lock = threading.Lock()
        self.index = sqlite3.connect(":memory:", check_same_thread=False)
        self.index.execute("CREATE VIRTUAL TABLE provisions USING fts5(id UNINDEXED, celex UNINDEXED, title, body)")
        for reg in regs:
            doc = read_document(reg)
            groups = structure(doc, reg)
            self.versions[reg.celex] = (digest(reg.output), len(groups["Article"]))
            for label, rows in groups.items():
                for row in rows:
                    uid = row["id"]
                    if uid in self.nodes:
                        raise ValueError(f"Duplicate provision {uid}")
                    self.nodes[uid] = row
                    if label == "Paragraph":
                        self.children[row["provision_id"]].append(uid)
                    self.index.execute("INSERT INTO provisions VALUES (?, ?, ?, ?)",
                                       (uid, reg.celex, row.get("title"), row.get("text")))
            for ref in document_mentions(doc):
                if ref["target_id"]:
                    self.links[ref["source_id"]].add(ref["target_id"])
        self.index.commit()

    def entry_nodes(self, text, celex, k):
        terms = " OR ".join(f'"{word}"' for word in text.split())
        with self.lock:
            return [row[0] for row in self.index.execute(
                "SELECT id FROM provisions WHERE provisions MATCH ? AND celex=? ORDER BY rank,id LIMIT ?",
                (terms, celex, k))]

    def expand(self, seeds, codes):
        """Match the one-hop traversal and ordering used by the Cypher query."""
        rows = []
        for rank, seed in enumerate(dict.fromkeys(seeds)):
            if seed not in self.nodes or self.nodes[seed]["celex"] not in codes:
                continue
            for source in self.children.get(seed, [seed]):
                origin = self.nodes[source]
                for focus in [source, *sorted(self.links.get(source, ()))]:
                    target = self.nodes.get(focus)
                    if not target or target["celex"] not in codes:
                        continue
                    for uid in self.children.get(focus, [focus]):
                        unit = self.nodes[uid]
                        if "text" in unit:
                            rows.append(dict(rank=rank, node_id=uid, celex=unit["celex"],
                                             citation=unit["citation"], text=unit["text"],
                                             provision_id=unit["provision_id"], from_seed=origin["citation"],
                                             via_reference=focus != source, external=target["celex"] != origin["celex"],
                                             pos=unit.get("position"), focus_id=focus, is_annex="roman" in target))
        return sorted(rows, key=lambda r: (r["rank"], not r["external"], r["via_reference"],
                                          not r["is_annex"], r["pos"] is None, r["pos"], r["node_id"]))
