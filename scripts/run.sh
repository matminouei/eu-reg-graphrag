#!/usr/bin/env bash
# Build the selected regulations in Qdrant and a dedicated Neo4j instance, then serve.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

usage() {
  echo "Usage: $0 [all|ai_act|cra]"
  echo "Default: all. Configure NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD and GROQ_API_KEY in .env."
  echo "This updates the configured Neo4j graph. Use a dedicated schema v2 database."
}

if (( $# > 1 )); then usage >&2; exit 2; fi
case "${1-all}" in
  -h|--help) usage; exit 0 ;;
  all|ai_act|cra) export REGULATIONS="${1-all}" ;;
  *) usage >&2; exit 2 ;;
esac

command -v uv >/dev/null || { echo "Install uv before running this script." >&2; exit 1; }
echo "[1/7] Installing locked dependencies for $REGULATIONS"
uv sync --frozen --inexact
run_python() { uv run --no-sync python "$@"; }

echo "[2/7] Checking Neo4j access"
run_python - <<'PY'
import os
from dotenv import load_dotenv
from src.graph.build_graph import connect

load_dotenv(".env")
missing = [key for key in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD") if not os.getenv(key)]
if missing:
    raise SystemExit("Set these values in .env before starting: " + ", ".join(missing))
if not os.getenv("GROQ_API_KEY"):
    print("GROQ_API_KEY is missing. Live answers will be unavailable.")
with connect() as driver:
    driver.verify_connectivity()
PY

echo "[3/7] Parsing EUR-Lex documents"
run_python - <<'PY'
from urllib.request import urlopen
from src.ingestion.eurlex_parser import ingest, parse_document, validate
from src.regulations import scope_regs

for reg in scope_regs():
    if not reg.source.exists():
        print(f"Downloading {reg.slug} from EUR-Lex")
        try:
            with urlopen(reg.source_url, timeout=60) as response:
                raw = response.read()
            # EUR-Lex may return an HTML access challenge with HTTP status 200.
            validate(parse_document(raw.decode("utf-8"), reg), reg)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Download failed ({exc}). Save {reg.source_url} as {reg.source} and retry.")
        reg.source.parent.mkdir(parents=True, exist_ok=True)
        reg.source.write_bytes(raw)
    ingest(reg)
PY

echo "[4/7] Creating chunks and resuming embeddings"
run_python -m src.retrieval.chunk
run_python -m src.retrieval.embed_corpus

echo "[5/7] Creating or refreshing the local Qdrant index"
run_python -c 'from src.retrieval.index import build_index; build_index(only_missing=True)'

echo "[6/7] Updating Neo4j and resolving references"
run_python -m src.graph.build_graph

echo "[7/7] Checking both stores before launching Streamlit"
run_python - <<'PY'
from src.app.health import run_checks

checks = run_checks()
if not all(checks[key]["ok"] for key in ("vector", "graph")):
    raise SystemExit("Both Qdrant and Neo4j must pass. Check the health report above.")
PY

exec uv run --no-sync streamlit run src/app/streamlit_app.py --server.port=8501
