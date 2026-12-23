"""Opt-in integration test. Only use an empty disposable local Neo4j instance."""

import os

import pytest
from neo4j import GraphDatabase

from src.graph.build_graph import build
from src.regulations import load_registry
from src.retrieval.graph_search import graph_retrieve
from src.retrieval.hybrid import hybrid_retrieve


@pytest.mark.skipif(not os.getenv("TEST_NEO4J_PORT"), reason="requires disposable Neo4j")
def test_disposable_graph():
    port = int(os.environ["TEST_NEO4J_PORT"])
    registry = load_registry()
    with GraphDatabase.driver(f"bolt://127.0.0.1:{port}", auth=None) as driver:
        def query(q):
            return driver.execute_query(q).records

        if query("MATCH (n) RETURN n LIMIT 1"):
            pytest.skip("Import test requires an empty disposable database")
        for order in [("cra", "ai_act"), ("ai_act", "cra")]:
            for slug in order:
                build(driver, [registry[slug]])
            build(driver, list(registry.values()))
            query("CALL db.awaitIndexes(30)")
            assert len(query("MATCH (a:Article {number:6}) RETURN a.id")) == 2
            assert not query("MATCH (d)-[:CONTAINS]->(n) WHERE d.celex <> n.celex RETURN n")
            assert not query("MATCH (n:Provision) WHERE NOT ()-[:CONTAINS]->(n) RETURN n")
            assert len(query("MATCH (n:Provision) RETURN n.id")) == 1339
            assert len(query("MATCH (:Provision)-[r:REFERENCES {scope:'external'}]->() RETURN r")) >= 5
            for scope in [("cra",), ("ai_act",), order]:
                units = graph_retrieve(driver, "What does Article 6 say?", scope)
                assert {u["celex"] for u in units} == {registry[k].celex for k in scope}
            linked = graph_retrieve(driver, "CRA Article 12(1)", order)
            assert any(u["external"] and u["provision_id"].endswith(":art_15") for u in linked)
            assert any("Annex III" in u["citation"] for u in
                       graph_retrieve(driver, "Article 6", ("ai_act",)))
            assert hybrid_retrieve(driver, "CRA Article 12", ("cra",))
            if order[0] == "cra":
                # Reset only the fixture nodes created in this initially empty database.
                query("MATCH (n) WHERE n:Provision OR n:Document DETACH DELETE n")


@pytest.mark.skipif(not os.getenv("TEST_NEO4J_PORT"), reason="requires populated disposable Neo4j")
def test_scoped_agent(monkeypatch):
    """Use real retrieval and LangGraph, intercept external generation and tracing."""
    from src.agent import agent
    from src.app.health import check_graph
    from src.eval.run_eval import cases, context_recall

    with GraphDatabase.driver(f"bolt://127.0.0.1:{int(os.environ['TEST_NEO4J_PORT'])}", auth=None) as driver:
        monkeypatch.setattr(agent, "get_driver", lambda: driver)
        monkeypatch.setattr(agent, "log_run", lambda *args: None)
        monkeypatch.setattr(agent, "generate_with_meta", lambda q, units: (
            "test", {}, 0, "\n".join(u["citation"] for u in units)))
        both = ("ai_act", "cra")
        assert "71 articles" in check_graph(driver, both)
        for reg in load_registry().values():
            for strategy in ("vector", "graph", "hybrid"):
                result = agent.ask_traced("What does Article 6 cover?", strategy, (reg.slug,))
                assert {p["celex"] for p in result["passages"]} == {reg.celex}
                assert not result["trace"]["retrieve"].get("fallback")
        for q in cases(both):
            if len(q["scope"]) == 2:
                for strategy in ("graph", "hybrid"):
                    result = agent.ask_traced(q["question"], strategy, both)
                    assert not result["trace"]["retrieve"].get("fallback")
                    assert context_recall(q["expected"], result["passages"]) == 1
