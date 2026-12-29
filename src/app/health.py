"""
Startup health check — verify each external dependency once and report plainly.

Only the vector index is required to serve answers; the knowledge graph (falls
back to vector search), Groq (needed for live answers; cached samples still
work) and Langfuse (tracing only) degrade instead of failing the app. Results
are printed to the container log and shown in the UI sidebar.

Run:  uv run python -m src.app.health        (exit code 1 if a required check fails)

As a CLI it first builds the Qdrant index if it's missing — the container runs it
at boot, so the index exists and the dependency status is in the logs before the
first visitor arrives (Streamlit only executes the app when a browser connects).
"""

import os
import sys

from dotenv import load_dotenv

load_dotenv()

def _vector_index():
    from src.regulations import scope_regs
    from src.retrieval.artifacts import load_artifacts
    from src.retrieval.index import get_client, current

    status = []
    for reg in scope_regs():
        _, _, meta = load_artifacts(reg)
        if not current(get_client(), reg, meta):
            raise RuntimeError(f"{reg.slug}: stale or missing vector index")
        status.append(f"{reg.slug} {meta['count']} chunks")
    return ", ".join(status)


def _knowledge_graph():
    from src.agent.agent import get_driver
    return check_graph(get_driver())


def check_graph(driver, scope=None):
    from src.regulations import scope_regs
    from src.retrieval.artifacts import digest, read_document

    from src.graph.embedded import EmbeddedGraph

    status = []
    for reg in scope_regs(scope):
        if isinstance(driver, EmbeddedGraph):
            version, n = driver.versions.get(reg.celex, (None, 0))
            if version != digest(reg.output):
                raise RuntimeError(f"{reg.slug}: stale or missing graph")
        else:
            n = driver.execute_query("""
                MATCH (d:Document {celex:$c,version:$v})-[:CONTAINS]->(a:Article {celex:$c})
                RETURN count(a) AS n
            """, c=reg.celex, v=digest(reg.output)).records[0]["n"]
        if n != len(read_document(reg)["articles"]):
            raise RuntimeError(f"{reg.slug}: stale or missing graph")
        status.append(f"{reg.slug} {n} articles")
    return ", ".join(status)


def _llm() -> str:
    from groq import Groq

    from src.config import GEN_MODEL
    available = {m.id for m in Groq(timeout=10).models.list().data}  # no tokens spent
    if GEN_MODEL not in available:
        raise RuntimeError(f"{GEN_MODEL} not offered by Groq")
    return GEN_MODEL


def _tracing() -> str:
    if not os.environ.get("LANGFUSE_PUBLIC_KEY"):
        raise RuntimeError("not configured")
    from langfuse import Langfuse
    if not Langfuse().auth_check():
        raise RuntimeError("auth failed")
    return "Langfuse"


# (key, label, required, check)
CHECKS = [
    ("vector", "Vector index", True, _vector_index),
    ("graph", "Knowledge graph", False, _knowledge_graph),
    ("llm", "LLM (Groq)", False, _llm),
    ("tracing", "Tracing", False, _tracing),
]


def run_checks() -> dict[str, dict]:
    """{key: {label, ok, required, detail}} — never raises."""
    report = {}
    for key, label, required, check in CHECKS:
        try:
            report[key] = {"label": label, "ok": True, "required": required, "detail": check()}
        except Exception as e:  # report, don't crash: most dependencies degrade gracefully
            report[key] = {"label": label, "ok": False, "required": required,
                           "detail": f"{type(e).__name__}: {e}"[:200]}
        status = "ok  " if report[key]["ok"] else ("FAIL" if required else "DEGR")
        print(f"[health] {status} {label}: {report[key]['detail']}", flush=True)
    return report


def healthy(report: dict) -> bool:
    return all(r["ok"] for r in report.values() if r["required"])


def ensure_index() -> None:
    from src.retrieval.index import build_index
    build_index(only_missing=True)


if __name__ == "__main__":
    ensure_index()
    sys.exit(0 if healthy(run_checks()) else 1)
