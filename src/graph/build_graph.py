"""Build selected documents in a dedicated Neo4j database, then resolve references."""

import argparse
import os

from dotenv import load_dotenv
from neo4j import GraphDatabase

from src.graph.load_references import load_references, resolve_references
from src.graph.load_structure import load_structure
from src.graph.schema import ensure_constraints
from src.regulations import cli_scope, scope_arg, scope_regs
from src.retrieval.artifacts import digest, read_document
from src.retrieval.graph_search import ensure_fulltext_index


def connect():
    load_dotenv()
    return GraphDatabase.driver(os.environ["NEO4J_URI"],
                                auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]))


def build(driver, regs):
    if driver.execute_query("""
        MATCH (n) WHERE (n:Document AND coalesce(n.schema_version,0) <> 2)
        OR ((n:Article OR n:Paragraph OR n:Annex OR n:Recital) AND NOT n:Provision)
        RETURN n LIMIT 1
    """).records:
        raise ValueError("Legacy or unrelated graph detected. Use a separate empty Neo4j database.")
    ensure_constraints(driver)
    ensure_fulltext_index(driver)
    with driver.session() as session:
        with session.begin_transaction() as tx:
            for reg in regs:
                doc = read_document(reg)
                load_structure(tx, doc, reg, digest(reg.output))
                load_references(tx, doc)
            resolve_references(tx)
            tx.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    scope_arg(parser)
    regs = scope_regs(cli_scope(parser.parse_args()))
    with connect() as driver:
        build(driver, regs)
