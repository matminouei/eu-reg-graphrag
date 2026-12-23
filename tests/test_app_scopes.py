"""Exercise Streamlit selection and chat without any external services."""

from pathlib import Path

import pytest

from src.regulations import load_registry


@pytest.mark.skipif(not all((r.output.parent / "manifest.json").exists() for r in load_registry().values()),
                    reason="requires both full artifact sets")
def test_app_scopes(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    from src.app import health
    from src.agent import agent
    from src.retrieval import index
    from qdrant_client import QdrantClient

    monkeypatch.setenv("REGULATIONS", "all")
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr(health, "run_checks", lambda: {
        "graph": {"ok": False, "label": "Neo4j", "detail": "offline"}})
    monkeypatch.setattr(agent, "log_run", lambda *args: None)
    monkeypatch.setattr(agent, "generate_with_meta", lambda q, units: (
        "Answer based on " + units[0]["citation"], {"total": 2, "prompt": 1, "completion": 1},
        0.1, units[0]["text"]))
    client = QdrantClient(":memory:")
    monkeypatch.setattr(index, "_client", client)
    try:
        app = AppTest.from_file("src/app/streamlit_app.py", default_timeout=45).run()
        assert not app.exception
        assert app.selectbox[0].options == ["AI Act", "CRA", "All regulations"]
        app.selectbox[0].select("CRA").run()
        app.radio[0].set_value("Vector (semantic)").run()
        app.chat_input[0].set_value("What does Article 6 cover?").run()
        assert not app.exception
        assert "CRA," in app.session_state["messages"][-1]["content"]
        app.selectbox[0].select("All regulations").run()
        assert not app.session_state["messages"]
        app.chat_input[0].set_value("What does Article 6 cover?").run()
        assert "Which regulation" in app.info[0].value
    finally:
        client.close()
