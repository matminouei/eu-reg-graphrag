"""Retry unresolved references after adding a regulation."""

from src.graph.build_graph import connect
from src.graph.load_references import resolve_references

if __name__ == "__main__":
    with connect() as driver, driver.session() as session:
        session.execute_write(resolve_references)
