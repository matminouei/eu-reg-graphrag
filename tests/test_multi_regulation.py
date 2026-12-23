"""Regression coverage for scope, identifiers, indexing, caches and scoring."""

import json
from dataclasses import replace
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from qdrant_client import QdrantClient

from src.agent import agent
from src.agent.scope import Clarification, resolve_scope
from src.app import cache
from src.config import GEN_MODEL, ROUTER_MODEL
from src.eval.run_eval import cases, context_recall
from src.graph.load_references import document_mentions, mentions
from src.graph.load_structure import structure
from src.ingestion.eurlex_parser import parse_document
from src.regulations import load_registry
from src.retrieval import embed_corpus, index
from src.retrieval.artifacts import DIM, VERSION, digest, load_artifacts, read_document
from src.retrieval.chunk import scoped_chunks
from src.retrieval.graph_search import graph_retrieve

REGS = load_registry()
BOTH = ("ai_act", "cra")


def test_scope_and_ambiguity():
    assert resolve_scope("CRA Article 12", BOTH) == ("cra",)
    assert resolve_scope("Compare both regulations", BOTH) == BOTH
    assert resolve_scope("AI Act and CRA", BOTH) == BOTH
    assert resolve_scope("2024/2847", BOTH) == ("cra",)
    with pytest.raises(Clarification):
        resolve_scope("Article 6", BOTH)
    with pytest.raises(Clarification):
        resolve_scope("AI Act", ("cra",))


def test_external_mentions_and_lists():
    c = REGS["cra"].celex
    refs = list(mentions("Articles 13 and 14, Article 6 of Regulation (EU) 2024/1689", c))
    assert [r["target_id"] for r in refs] == [
        f"{c}:article:art_13", f"{c}:article:art_14", "32024R1689:article:art_6"]
    assert all(r["scope"] == "external" and r["target_id"] is None for r in
               mentions("Article 7 of that Regulation and Annex II to Directive 2014/35/EU", c))
    assert len(list(mentions("Articles 1 to 5", c))) == 5


def test_scoped_seed_selection(monkeypatch):
    monkeypatch.setattr("src.retrieval.graph_search.entry_nodes", lambda *args: [])
    monkeypatch.setattr("src.retrieval.graph_search.expand_from_seeds", lambda d, s, *args: s)
    assert graph_retrieve(None, "Compare AI Act Article 15 and CRA Annex I", BOTH) == [
        "32024R1689:article:art_15", "32024R2847:annex:anx_I"]


def test_scoped_fallback(monkeypatch):
    def offline():
        raise ConnectionError
    monkeypatch.setattr(agent, "get_driver", offline)
    monkeypatch.setattr(agent, "_graph_down_until", 0)
    monkeypatch.setattr(agent, "search", lambda q, k, scope: [scope])
    monkeypatch.setattr(agent, "hit_unit", lambda s: {"text": "test", "citation": s[0]})
    result = agent.graph_node({"query": "Article 6", "scope": ("cra",)})
    assert result["passages"][0]["citation"] == "cra"


def test_cache_and_eval_cannot_cross_laws(monkeypatch):
    monkeypatch.setattr(cache, "versions", lambda scope: {"cra": "v1"})
    entry = {"gen_model": GEN_MODEL, "router_model": ROUTER_MODEL, "scope": ["cra"],
             "versions": {"cra": "v1"}, "strategy": "graph"}
    assert cache.lookup({"q": entry}, "q", None, ("cra",))
    assert cache.lookup({"q": entry}, "q", None, ("ai_act",)) is None
    entry["versions"] = {"cra": "stale"}
    assert cache.lookup({"q": entry}, "q", None, ("cra",)) is None
    assert context_recall(["32024R1689:article:art_6"], [{"provision_id": "32024R2847:article:art_6"}]) == 0
    assert len(list(cases(BOTH))) == 18


class Tokenizer:
    def encode(self, text):
        from types import SimpleNamespace
        return SimpleNamespace(overflowing=[], ids=text.split())


def test_annex_paths_and_typed_ids():
    reg = REGS["cra"]
    doc = parse_document(Path("tests/fixtures/cra.html").read_text(), reg)
    groups = structure(doc, reg)
    assert groups["Paragraph"][0]["id"] != groups["Article"][0]["id"]
    chunks = list(scoped_chunks(doc, reg, Tokenizer()))
    assert [c["citation"] for c in chunks if "annex" in c] == [
        "CRA, Annex III, Class I, 1.", "CRA, Annex III, Class II, 1."]


def test_checkpoint_and_scoped_refresh(tmp_path, monkeypatch):
    calls = []

    def embed(texts):
        calls.extend(texts)
        return [np.full(DIM, len(calls), dtype=np.float32) for _ in texts]

    monkeypatch.setattr(embed_corpus, "embed_passages", embed)
    regs = {s: replace(reg, output=tmp_path / s / "document.json") for s, reg in REGS.items()}
    monkeypatch.setattr(index, "scope_regs", lambda scope: [regs[k] for k in scope])

    def prepare(slug, texts):
        reg = regs[slug]
        reg.output.parent.mkdir(exist_ok=True)
        reg.output.write_text(json.dumps({"celex": reg.celex, "title": reg.title, "articles": []}))
        path = reg.output.parent / "chunks.jsonl"
        path.write_text("\n".join(json.dumps({"celex": reg.celex, "chunk_id": f"{reg.celex}:{i}",
                                              "text": t}) for i, t in enumerate(texts)))
        meta = {"document": digest(reg.output), "chunks": digest(path), "version": VERSION}
        (path.parent / "chunks.meta.json").write_text(json.dumps(meta))
        embed_corpus.embed_corpus(reg)

    with closing(QdrantClient(":memory:")) as client:
        prepare("cra", ["one", "two"])
        prepare("ai_act", ["three"])
        index.build_index(BOTH, client=client)
        embed_corpus.embed_corpus(regs["cra"])
        assert calls == ["one", "two", "three"]
        prepare("cra", ["new", "two"])
        assert calls[-2:] == ["new", "two"]
        prepare("cra", ["new"])
        index.build_index(("cra",), client=client)
        assert client.count(index.COLLECTION).count == 2
        assert index.current(client, regs["ai_act"], load_artifacts(regs["ai_act"])[2])


@pytest.mark.skipif(not all((r.output.parent / "manifest.json").exists() for r in REGS.values()),
                    reason="requires both full artifact sets")
def test_full_vector_and_edge_integrity():
    all_ids = set()
    for reg in REGS.values():
        doc = read_document(reg)
        ids = {x["id"] for rows in structure(doc, reg).values() for x in rows}
        assert not all_ids.intersection(ids)
        all_ids.update(ids)
        rows, _, _ = load_artifacts(reg)
        assert all(r["node_id"] in ids and 0 < len(r["text"]) <= 2000 for r in rows)
    refs = {(r["source_id"], r["target_id"]) for r in document_mentions(read_document(REGS["cra"]))}
    for source, target in [("012.001", 15), ("012.002", 43), ("012.003", 6),
                           ("012.004", 57), ("052.014", 6)]:
        assert (f"32024R2847:paragraph:{source}", f"32024R1689:article:art_{target}") in refs
